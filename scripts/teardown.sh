#!/bin/bash

set -e

# Colors for output
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
NC='\033[0m' # No Color

# Configuration
AWS_REGION=${AWS_REGION:-"us-east-1"}
CLUSTER_NAME="supabase-eks"
NAMESPACE="supabase"

# Function to print colored output
print_status() {
    echo -e "${BLUE}[INFO]${NC} $1"
}

print_success() {
    echo -e "${GREEN}[SUCCESS]${NC} $1"
}

print_warning() {
    echo -e "${YELLOW}[WARNING]${NC} $1"
}

print_error() {
    echo -e "${RED}[ERROR]${NC} $1"
}

# Function to confirm destruction
confirm_destruction() {
    echo "=========================================="
    echo "        ⚠️  DESTRUCTION WARNING ⚠️"
    echo "=========================================="
    echo ""
    echo "This script will PERMANENTLY DELETE:"
    echo "• EKS cluster and all workloads"
    echo "• RDS PostgreSQL database and all data"
    echo "• S3 bucket and all files"
    echo "• VPC and all networking resources"
    echo "• Secrets Manager secrets"
    echo "• All associated AWS resources"
    echo ""
    echo "This action CANNOT be undone!"
    echo ""
    
    read -p "Are you absolutely sure you want to continue? Type 'DELETE' to confirm: " confirmation
    
    if [ "$confirmation" != "DELETE" ]; then
        print_status "Destruction cancelled."
        exit 0
    fi
    
    print_warning "Starting destruction in 10 seconds. Press Ctrl+C to cancel..."
    sleep 10
}

# Function to remove Kubernetes resources
cleanup_kubernetes() {
    print_status "Cleaning up Kubernetes resources..."
    
    # Check if kubectl is configured
    if ! kubectl cluster-info &> /dev/null; then
        print_warning "Cannot connect to Kubernetes cluster. Skipping Kubernetes cleanup."
        return 0
    fi
    
    # Remove Supabase Helm release
    print_status "Removing Supabase Helm release..."
    if helm list -n $NAMESPACE | grep -q supabase; then
        helm uninstall supabase -n $NAMESPACE --timeout 10m || print_warning "Failed to remove Supabase release"
    fi
    
    # Remove External Secrets
    print_status "Removing External Secrets Operator..."
    if helm list -n external-secrets-system | grep -q external-secrets; then
        helm uninstall external-secrets -n external-secrets-system --timeout 5m || print_warning "Failed to remove External Secrets Operator"
    fi
    
    # Remove AWS Load Balancer Controller
    print_status "Removing AWS Load Balancer Controller..."
    kubectl delete -f k8s/aws-load-balancer-controller.yaml --ignore-not-found=true || print_warning "Failed to remove AWS Load Balancer Controller"
    
    # Remove Cluster Autoscaler
    print_status "Removing Cluster Autoscaler..."
    kubectl delete -f k8s/cluster-autoscaler.yaml --ignore-not-found=true || print_warning "Failed to remove Cluster Autoscaler"
    
    # Remove External Secrets configuration
    print_status "Removing External Secrets configuration..."
    kubectl delete -f k8s/external-secrets.yaml --ignore-not-found=true || print_warning "Failed to remove External Secrets configuration"
    
    # Delete namespaces
    print_status "Removing namespaces..."
    kubectl delete namespace $NAMESPACE --ignore-not-found=true --timeout=300s || print_warning "Failed to remove $NAMESPACE namespace"
    kubectl delete namespace external-secrets-system --ignore-not-found=true --timeout=300s || print_warning "Failed to remove external-secrets-system namespace"
    
    print_success "Kubernetes cleanup completed"
}

# Function to cleanup Load Balancers manually
cleanup_load_balancers() {
    print_status "Cleaning up Load Balancers..."
    
    # Find and delete ALBs created by the controller
    local albs=$(aws elbv2 describe-load-balancers \
        --query 'LoadBalancers[?contains(LoadBalancerName, `k8s-supabase`) || contains(Tags[?Key==`kubernetes.io/cluster/supabase-eks`].Value, `owned`)].LoadBalancerArn' \
        --output text 2>/dev/null || echo "")
    
    if [ -n "$albs" ]; then
        for alb_arn in $albs; do
            print_status "Deleting Load Balancer: $alb_arn"
            aws elbv2 delete-load-balancer --load-balancer-arn "$alb_arn" || print_warning "Failed to delete Load Balancer"
        done
        
        # Wait for Load Balancers to be deleted
        print_status "Waiting for Load Balancers to be deleted..."
        sleep 30
    fi
    
    # Find and delete target groups
    local target_groups=$(aws elbv2 describe-target-groups \
        --query 'TargetGroups[?contains(TargetGroupName, `k8s-supabase`)].TargetGroupArn' \
        --output text 2>/dev/null || echo "")
    
    if [ -n "$target_groups" ]; then
        for tg_arn in $target_groups; do
            print_status "Deleting Target Group: $tg_arn"
            aws elbv2 delete-target-group --target-group-arn "$tg_arn" || print_warning "Failed to delete Target Group"
        done
    fi
    
    print_success "Load Balancer cleanup completed"
}

# Function to cleanup S3 bucket contents
cleanup_s3_contents() {
    print_status "Cleaning up S3 bucket contents..."
    
    # Find the Supabase storage bucket
    local bucket_name=$(aws s3api list-buckets \
        --query 'Buckets[?contains(Name, `supabase-storage`)].Name | [0]' \
        --output text 2>/dev/null || echo "")
    
    if [ -n "$bucket_name" ] && [ "$bucket_name" != "None" ]; then
        print_status "Emptying S3 bucket: $bucket_name"
        
        # Delete all objects including versions
        aws s3 rm s3://$bucket_name --recursive || print_warning "Failed to empty S3 bucket"
        
        # Delete all object versions if versioning is enabled
        aws s3api delete-objects \
            --bucket $bucket_name \
            --delete "$(aws s3api list-object-versions \
                --bucket $bucket_name \
                --output json \
                --query '{Objects: Versions[].{Key:Key,VersionId:VersionId}}')" 2>/dev/null || true
        
        # Delete all delete markers
        aws s3api delete-objects \
            --bucket $bucket_name \
            --delete "$(aws s3api list-object-versions \
                --bucket $bucket_name \
                --output json \
                --query '{Objects: DeleteMarkers[].{Key:Key,VersionId:VersionId}}')" 2>/dev/null || true
        
        print_success "S3 bucket emptied"
    else
        print_warning "S3 bucket not found"
    fi
}

# Function to cleanup security groups
cleanup_security_groups() {
    print_status "Cleaning up additional security groups..."
    
    # Find security groups created by ALB controller
    local alb_sgs=$(aws ec2 describe-security-groups \
        --filters "Name=tag:elbv2.k8s.aws/cluster,Values=supabase-eks" \
        --query 'SecurityGroups[].GroupId' \
        --output text 2>/dev/null || echo "")
    
    if [ -n "$alb_sgs" ]; then
        for sg in $alb_sgs; do
            print_status "Deleting security group: $sg"
            aws ec2 delete-security-group --group-id $sg 2>/dev/null || print_warning "Failed to delete security group $sg"
        done
    fi
    
    print_success "Security group cleanup completed"
}

# Function to destroy infrastructure
destroy_infrastructure() {
    print_status "Destroying infrastructure with CDKTF..."
    
    # Run CDKTF destroy
    if [ -f "cdktf.out/stacks/supabase-aws/cdk.tf.json" ]; then
        cdktf destroy supabase-aws --auto-approve || {
            print_error "CDKTF destroy failed. You may need to manually clean up remaining resources."
            
            # List remaining resources
            print_status "Checking for remaining resources..."
            
            # Check for EKS cluster
            if aws eks describe-cluster --name $CLUSTER_NAME &> /dev/null; then
                print_warning "EKS cluster still exists: $CLUSTER_NAME"
            fi
            
            # Check for RDS cluster
            if aws rds describe-db-clusters --db-cluster-identifier supabase-postgres &> /dev/null; then
                print_warning "RDS cluster still exists: supabase-postgres"
            fi
            
            # Check for VPC
            local vpc_id=$(aws ec2 describe-vpcs --filters "Name=tag:Name,Values=supabase-vpc" --query 'Vpcs[0].VpcId' --output text 2>/dev/null || echo "")
            if [ -n "$vpc_id" ] && [ "$vpc_id" != "None" ]; then
                print_warning "VPC still exists: $vpc_id"
            fi
            
            return 1
        }
    else
        print_error "CDKTF state not found. Cannot destroy infrastructure automatically."
        print_status "You may need to manually delete AWS resources through the console."
        return 1
    fi
    
    print_success "Infrastructure destroyed successfully"
}

# Function to verify cleanup
verify_cleanup() {
    print_status "Verifying cleanup..."
    
    local remaining_resources=0
    
    # Check EKS cluster
    if aws eks describe-cluster --name $CLUSTER_NAME &> /dev/null; then
        print_warning "EKS cluster still exists: $CLUSTER_NAME"
        ((remaining_resources++))
    else
        print_success "EKS cluster removed"
    fi
    
    # Check RDS cluster
    if aws rds describe-db-clusters --db-cluster-identifier supabase-postgres &> /dev/null; then
        print_warning "RDS cluster still exists: supabase-postgres"
        ((remaining_resources++))
    else
        print_success "RDS cluster removed"
    fi
    
    # Check VPC
    local vpc_id=$(aws ec2 describe-vpcs --filters "Name=tag:Name,Values=supabase-vpc" --query 'Vpcs[0].VpcId' --output text 2>/dev/null || echo "")
    if [ -n "$vpc_id" ] && [ "$vpc_id" != "None" ]; then
        print_warning "VPC still exists: $vpc_id"
        ((remaining_resources++))
    else
        print_success "VPC removed"
    fi
    
    # Check S3 bucket
    local bucket_name=$(aws s3api list-buckets --query 'Buckets[?contains(Name, `supabase-storage`)].Name | [0]' --output text 2>/dev/null || echo "")
    if [ -n "$bucket_name" ] && [ "$bucket_name" != "None" ]; then
        print_warning "S3 bucket still exists: $bucket_name"
        ((remaining_resources++))
    else
        print_success "S3 bucket removed"
    fi
    
    # Check secrets
    local secrets_count=$(aws secretsmanager list-secrets --query 'SecretList[?contains(Name, `supabase/`)].Name | length(@)' --output text 2>/dev/null || echo "0")
    if [ "$secrets_count" != "0" ]; then
        print_warning "$secrets_count secrets still exist"
        ((remaining_resources++))
    else
        print_success "All secrets removed"
    fi
    
    return $remaining_resources
}

# Main teardown function
main() {
    echo "=========================================="
    echo "    SUPABASE AWS TEARDOWN SCRIPT"
    echo "=========================================="
    echo ""
    
    confirm_destruction
    
    print_status "Starting teardown process..."
    
    cleanup_kubernetes
    cleanup_load_balancers
    cleanup_s3_contents
    
    # Small delay to allow AWS resources to settle
    print_status "Waiting for resources to settle..."
    sleep 30
    
    cleanup_security_groups
    destroy_infrastructure
    
    # Final verification
    verify_cleanup
    local remaining=$?
    
    echo ""
    echo "=========================================="
    echo "         TEARDOWN COMPLETE"
    echo "=========================================="
    
    if [ $remaining -eq 0 ]; then
        print_success "All resources have been successfully removed! 🧹"
        print_status "Your AWS account should no longer be charged for Supabase resources."
    else
        print_warning "Teardown completed with $remaining remaining resources."
        print_status "Please check the AWS Console and manually remove any remaining resources."
        print_status "Common remaining resources to check:"
        echo "• EC2 Load Balancers"
        echo "• EC2 Security Groups" 
        echo "• CloudWatch Log Groups"
        echo "• IAM Roles and Policies"
        echo "• Route53 Records (if any)"
    fi
    
    echo ""
    print_status "Thank you for using Supabase on AWS! 👋"
    echo "=========================================="
}

# Run main function
main "$@"