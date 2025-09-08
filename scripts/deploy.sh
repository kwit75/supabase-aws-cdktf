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

# Function to check prerequisites
check_prerequisites() {
    print_status "Checking prerequisites..."
    
    # Check if required tools are installed
    local tools=("aws" "kubectl" "helm" "cdktf")
    for tool in "${tools[@]}"; do
        if ! command -v $tool &> /dev/null; then
            print_error "$tool is not installed. Please install it first."
            exit 1
        fi
    done
    
    # Check AWS CLI configuration
    if ! aws sts get-caller-identity &> /dev/null; then
        print_error "AWS CLI is not configured. Please run 'aws configure' first."
        exit 1
    fi
    
    print_success "All prerequisites are met!"
}

# Function to deploy infrastructure
deploy_infrastructure() {
    print_status "Deploying infrastructure with CDKTF..."
    
    # Install Python dependencies
    print_status "Installing Python dependencies..."
    pip install -r requirements.txt
    
    # Synthesize CDKTF
    print_status "Synthesizing CDKTF configuration..."
    cdktf synth
    
    # Deploy infrastructure
    print_status "Deploying infrastructure... This may take 15-20 minutes."
    cdktf deploy supabase-aws --auto-approve
    
    print_success "Infrastructure deployed successfully!"
}

# Function to configure kubectl
configure_kubectl() {
    print_status "Configuring kubectl for EKS cluster..."
    
    aws eks update-kubeconfig \
        --region $AWS_REGION \
        --name $CLUSTER_NAME \
        --alias $CLUSTER_NAME
    
    # Test cluster connectivity
    if kubectl cluster-info &> /dev/null; then
        print_success "Successfully connected to EKS cluster!"
    else
        print_error "Failed to connect to EKS cluster"
        exit 1
    fi
}

# Function to install essential cluster components
install_cluster_components() {
    print_status "Installing essential cluster components..."
    
    # Create namespace
    kubectl create namespace $NAMESPACE --dry-run=client -o yaml | kubectl apply -f -
    
    # Install External Secrets Operator
    print_status "Installing External Secrets Operator..."
    helm repo add external-secrets https://charts.external-secrets.io
    helm repo update
    
    helm upgrade --install external-secrets external-secrets/external-secrets \
        --namespace external-secrets-system \
        --create-namespace \
        --version 0.9.11 \
        --set installCRDs=true \
        --set webhook.port=9443 \
        --set certController.enable=true
    
    # Wait for External Secrets Operator to be ready
    kubectl wait --for=condition=available --timeout=300s deployment/external-secrets -n external-secrets-system
    kubectl wait --for=condition=available --timeout=300s deployment/external-secrets-webhook -n external-secrets-system
    kubectl wait --for=condition=available --timeout=300s deployment/external-secrets-cert-controller -n external-secrets-system
    
    # Install AWS Load Balancer Controller
    print_status "Installing AWS Load Balancer Controller..."
    
    # Get VPC ID
    VPC_ID=$(aws ec2 describe-vpcs \
        --filters "Name=tag:Name,Values=supabase-vpc" \
        --query 'Vpcs[0].VpcId' \
        --output text)
    
    # Update AWS Load Balancer Controller manifest with VPC ID
    sed -i.bak "s/value: \"\"/value: \"$VPC_ID\"/g" k8s/aws-load-balancer-controller.yaml
    
    # Get Load Balancer Controller Role ARN
    LB_CONTROLLER_ROLE_ARN=$(aws iam get-role \
        --role-name supabase-aws-load-balancer-controller-role \
        --query 'Role.Arn' \
        --output text)
    
    # Update Service Account with Role ARN
    sed -i.bak "s|eks.amazonaws.com/role-arn: \"\"|eks.amazonaws.com/role-arn: \"$LB_CONTROLLER_ROLE_ARN\"|g" k8s/aws-load-balancer-controller.yaml
    
    # Apply AWS Load Balancer Controller
    kubectl apply -f k8s/aws-load-balancer-controller.yaml
    
    # Wait for AWS Load Balancer Controller to be ready
    kubectl wait --for=condition=available --timeout=300s deployment/aws-load-balancer-controller -n kube-system
    
    # Install Cluster Autoscaler
    print_status "Installing Cluster Autoscaler..."
    
    # Get Cluster Autoscaler Role ARN
    CLUSTER_AUTOSCALER_ROLE_ARN=$(aws iam get-role \
        --role-name supabase-cluster-autoscaler-role \
        --query 'Role.Arn' \
        --output text)
    
    # Update Service Account with Role ARN
    sed -i.bak "s|eks.amazonaws.com/role-arn: \"\"|eks.amazonaws.com/role-arn: \"$CLUSTER_AUTOSCALER_ROLE_ARN\"|g" k8s/cluster-autoscaler.yaml
    
    # Apply Cluster Autoscaler
    kubectl apply -f k8s/cluster-autoscaler.yaml
    
    # Wait for Cluster Autoscaler to be ready
    kubectl wait --for=condition=available --timeout=300s deployment/cluster-autoscaler -n kube-system
    
    print_success "Essential cluster components installed!"
}

# Function to configure External Secrets
configure_external_secrets() {
    print_status "Configuring External Secrets Operator..."
    
    # Get External Secrets Role ARN
    EXTERNAL_SECRETS_ROLE_ARN=$(aws iam get-role \
        --role-name supabase-external-secrets-role \
        --query 'Role.Arn' \
        --output text)
    
    # Update Service Account with Role ARN
    sed -i.bak "s|eks.amazonaws.com/role-arn: \"\"|eks.amazonaws.com/role-arn: \"$EXTERNAL_SECRETS_ROLE_ARN\"|g" k8s/external-secrets.yaml
    
    # Apply External Secrets configuration
    kubectl apply -f k8s/external-secrets.yaml
    
    # Wait for secrets to be created
    print_status "Waiting for secrets to be synchronized..."
    sleep 30
    
    # Check if secrets were created successfully
    local secrets=("supabase-database" "supabase-jwt" "supabase-api-keys" "supabase-storage" "supabase-kong" "supabase-auth")
    for secret in "${secrets[@]}"; do
        kubectl wait --for=condition=Ready --timeout=300s externalsecret/$secret-secret -n $NAMESPACE
    done
    
    print_success "External Secrets configured successfully!"
}

# Function to deploy Supabase
deploy_supabase() {
    print_status "Deploying Supabase..."
    
    # Add Supabase Helm repository
    helm repo add supabase https://supabase-community.github.io/supabase-kubernetes
    helm repo update
    
    # Deploy Supabase with custom values
    helm upgrade --install supabase supabase/supabase \
        --namespace $NAMESPACE \
        --values k8s/values.yaml \
        --timeout 15m \
        --wait
    
    print_success "Supabase deployed successfully!"
}

# Function to get deployment information
get_deployment_info() {
    print_status "Gathering deployment information..."
    
    # Get Load Balancer URL
    print_status "Waiting for Load Balancer to be provisioned..."
    
    local lb_hostname=""
    local max_attempts=60
    local attempt=0
    
    while [[ $attempt -lt $max_attempts ]]; do
        lb_hostname=$(kubectl get ingress -n $NAMESPACE -o jsonpath='{.items[0].status.loadBalancer.ingress[0].hostname}' 2>/dev/null || true)
        
        if [[ -n "$lb_hostname" ]]; then
            break
        fi
        
        echo "Waiting for Load Balancer... (attempt $((attempt + 1))/$max_attempts)"
        sleep 30
        ((attempt++))
    done
    
    if [[ -n "$lb_hostname" ]]; then
        print_success "Load Balancer provisioned: https://$lb_hostname"
    else
        print_warning "Load Balancer not ready yet. Check the AWS Console for ALB status."
    fi
    
    # Get RDS endpoint
    local rds_endpoint=$(aws rds describe-db-clusters \
        --db-cluster-identifier supabase-postgres \
        --query 'DBClusters[0].Endpoint' \
        --output text 2>/dev/null || echo "Not available")
    
    # Get S3 bucket name
    local s3_bucket=$(aws s3api list-buckets \
        --query 'Buckets[?contains(Name, `supabase-storage`)].Name | [0]' \
        --output text 2>/dev/null || echo "Not available")
    
    echo ""
    echo "=========================================="
    echo "         DEPLOYMENT INFORMATION"
    echo "=========================================="
    echo "Cluster Name: $CLUSTER_NAME"
    echo "Region: $AWS_REGION"
    echo "Namespace: $NAMESPACE"
    echo "Load Balancer URL: https://$lb_hostname"
    echo "RDS Endpoint: $rds_endpoint"
    echo "S3 Bucket: $s3_bucket"
    echo ""
    echo "To access Supabase Studio: https://$lb_hostname/studio"
    echo "API Base URL: https://$lb_hostname"
    echo ""
    echo "Run 'kubectl get all -n $NAMESPACE' to see all deployed resources."
    echo "=========================================="
}

# Main deployment function
main() {
    echo "=========================================="
    echo "    SUPABASE AWS DEPLOYMENT SCRIPT"
    echo "=========================================="
    echo ""
    
    check_prerequisites
    deploy_infrastructure
    configure_kubectl
    install_cluster_components
    configure_external_secrets
    deploy_supabase
    get_deployment_info
    
    print_success "Deployment completed successfully!"
    print_status "Check the README.md for next steps and verification procedures."
}

# Run main function
main "$@"