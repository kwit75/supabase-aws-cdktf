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

# Function to check if a command succeeded
check_status() {
    if [ $? -eq 0 ]; then
        print_success "$1"
        return 0
    else
        print_error "$1"
        return 1
    fi
}

# Function to verify infrastructure
verify_infrastructure() {
    print_status "Verifying AWS infrastructure..."
    
    local errors=0
    
    # Check VPC
    print_status "Checking VPC..."
    if aws ec2 describe-vpcs --filters "Name=tag:Name,Values=supabase-vpc" --query 'Vpcs[0].VpcId' --output text | grep -q "vpc-"; then
        print_success "VPC is created"
    else
        print_error "VPC not found"
        ((errors++))
    fi
    
    # Check EKS Cluster
    print_status "Checking EKS cluster..."
    if aws eks describe-cluster --name $CLUSTER_NAME --query 'cluster.status' --output text | grep -q "ACTIVE"; then
        print_success "EKS cluster is active"
    else
        print_error "EKS cluster is not active"
        ((errors++))
    fi
    
    # Check RDS Cluster
    print_status "Checking RDS cluster..."
    if aws rds describe-db-clusters --db-cluster-identifier supabase-postgres --query 'DBClusters[0].Status' --output text | grep -q "available"; then
        print_success "RDS cluster is available"
    else
        print_error "RDS cluster is not available"
        ((errors++))
    fi
    
    # Check S3 Bucket
    print_status "Checking S3 bucket..."
    if aws s3api list-buckets --query 'Buckets[?contains(Name, `supabase-storage`)].Name | [0]' --output text | grep -q "supabase-storage"; then
        print_success "S3 bucket exists"
    else
        print_error "S3 bucket not found"
        ((errors++))
    fi
    
    # Check Secrets Manager
    print_status "Checking Secrets Manager..."
    local secrets=("supabase/database" "supabase/jwt-secret" "supabase/api-keys" "supabase/storage" "supabase/kong" "supabase/auth")
    for secret in "${secrets[@]}"; do
        if aws secretsmanager describe-secret --secret-id "$secret" &> /dev/null; then
            print_success "Secret $secret exists"
        else
            print_error "Secret $secret not found"
            ((errors++))
        fi
    done
    
    return $errors
}

# Function to verify Kubernetes cluster
verify_kubernetes() {
    print_status "Verifying Kubernetes cluster..."
    
    local errors=0
    
    # Check cluster connectivity
    print_status "Checking cluster connectivity..."
    if kubectl cluster-info &> /dev/null; then
        print_success "Kubectl can connect to cluster"
    else
        print_error "Cannot connect to cluster"
        ((errors++))
        return $errors
    fi
    
    # Check nodes
    print_status "Checking cluster nodes..."
    local ready_nodes=$(kubectl get nodes --no-headers | grep -c "Ready")
    if [ $ready_nodes -ge 2 ]; then
        print_success "$ready_nodes nodes are ready"
    else
        print_error "Not enough ready nodes ($ready_nodes)"
        ((errors++))
    fi
    
    # Check essential components
    print_status "Checking essential components..."
    
    # External Secrets Operator
    if kubectl get deployment external-secrets -n external-secrets-system &> /dev/null; then
        if kubectl get deployment external-secrets -n external-secrets-system -o jsonpath='{.status.readyReplicas}' | grep -q "1"; then
            print_success "External Secrets Operator is running"
        else
            print_error "External Secrets Operator is not ready"
            ((errors++))
        fi
    else
        print_error "External Secrets Operator not found"
        ((errors++))
    fi
    
    # AWS Load Balancer Controller
    if kubectl get deployment aws-load-balancer-controller -n kube-system &> /dev/null; then
        local ready_replicas=$(kubectl get deployment aws-load-balancer-controller -n kube-system -o jsonpath='{.status.readyReplicas}')
        if [ "$ready_replicas" -ge 1 ]; then
            print_success "AWS Load Balancer Controller is running"
        else
            print_error "AWS Load Balancer Controller is not ready"
            ((errors++))
        fi
    else
        print_error "AWS Load Balancer Controller not found"
        ((errors++))
    fi
    
    # Cluster Autoscaler
    if kubectl get deployment cluster-autoscaler -n kube-system &> /dev/null; then
        if kubectl get deployment cluster-autoscaler -n kube-system -o jsonpath='{.status.readyReplicas}' | grep -q "1"; then
            print_success "Cluster Autoscaler is running"
        else
            print_error "Cluster Autoscaler is not ready"
            ((errors++))
        fi
    else
        print_error "Cluster Autoscaler not found"
        ((errors++))
    fi
    
    return $errors
}

# Function to verify External Secrets
verify_external_secrets() {
    print_status "Verifying External Secrets..."
    
    local errors=0
    
    # Check if secrets are created in Kubernetes
    local k8s_secrets=("supabase-database" "supabase-jwt" "supabase-api-keys" "supabase-storage" "supabase-kong" "supabase-auth")
    for secret in "${k8s_secrets[@]}"; do
        if kubectl get secret "$secret" -n $NAMESPACE &> /dev/null; then
            print_success "Kubernetes secret $secret exists"
        else
            print_error "Kubernetes secret $secret not found"
            ((errors++))
        fi
    done
    
    # Check ExternalSecret resources
    local external_secrets=("supabase-database-secret" "supabase-jwt-secret" "supabase-api-keys-secret" "supabase-storage-secret" "supabase-kong-secret" "supabase-auth-secret")
    for ext_secret in "${external_secrets[@]}"; do
        if kubectl get externalsecret "$ext_secret" -n $NAMESPACE &> /dev/null; then
            local status=$(kubectl get externalsecret "$ext_secret" -n $NAMESPACE -o jsonpath='{.status.conditions[0].reason}')
            if [ "$status" = "SecretSynced" ]; then
                print_success "ExternalSecret $ext_secret is synced"
            else
                print_error "ExternalSecret $ext_secret is not synced (status: $status)"
                ((errors++))
            fi
        else
            print_error "ExternalSecret $ext_secret not found"
            ((errors++))
        fi
    done
    
    return $errors
}

# Function to verify Supabase deployment
verify_supabase() {
    print_status "Verifying Supabase deployment..."
    
    local errors=0
    
    # Check if Supabase namespace exists
    if kubectl get namespace $NAMESPACE &> /dev/null; then
        print_success "Supabase namespace exists"
    else
        print_error "Supabase namespace not found"
        ((errors++))
        return $errors
    fi
    
    # Check Supabase components
    local components=("studio" "kong" "auth" "rest" "realtime" "storage" "meta")
    for component in "${components[@]}"; do
        local deployment_name=$(kubectl get deployment -n $NAMESPACE -l app.kubernetes.io/name=$component -o name 2>/dev/null | head -1)
        if [ -n "$deployment_name" ]; then
            local ready_replicas=$(kubectl get $deployment_name -n $NAMESPACE -o jsonpath='{.status.readyReplicas}' 2>/dev/null || echo "0")
            local desired_replicas=$(kubectl get $deployment_name -n $NAMESPACE -o jsonpath='{.status.replicas}' 2>/dev/null || echo "0")
            
            if [ "$ready_replicas" = "$desired_replicas" ] && [ "$ready_replicas" != "0" ]; then
                print_success "$component is running ($ready_replicas/$desired_replicas replicas)"
            else
                print_error "$component is not ready ($ready_replicas/$desired_replicas replicas)"
                ((errors++))
            fi
        else
            print_error "$component deployment not found"
            ((errors++))
        fi
    done
    
    # Check services
    local services=("studio" "kong" "auth" "rest" "realtime" "storage" "meta")
    for service in "${services[@]}"; do
        if kubectl get service -n $NAMESPACE | grep -q $service; then
            print_success "$service service exists"
        else
            print_error "$service service not found"
            ((errors++))
        fi
    done
    
    return $errors
}

# Function to verify ingress and load balancer
verify_ingress() {
    print_status "Verifying Ingress and Load Balancer..."
    
    local errors=0
    
    # Check if ingress exists
    if kubectl get ingress -n $NAMESPACE &> /dev/null; then
        print_success "Ingress resource exists"
        
        # Check if Load Balancer is provisioned
        local lb_hostname=$(kubectl get ingress -n $NAMESPACE -o jsonpath='{.items[0].status.loadBalancer.ingress[0].hostname}' 2>/dev/null || echo "")
        
        if [ -n "$lb_hostname" ]; then
            print_success "Load Balancer is provisioned: $lb_hostname"
            
            # Test Load Balancer connectivity
            print_status "Testing Load Balancer connectivity..."
            if curl -s --max-time 10 "https://$lb_hostname/health" &> /dev/null; then
                print_success "Load Balancer is accessible"
            else
                print_warning "Load Balancer may not be fully ready (health check failed)"
            fi
        else
            print_error "Load Balancer is not provisioned yet"
            ((errors++))
        fi
    else
        print_error "Ingress resource not found"
        ((errors++))
    fi
    
    return $errors
}

# Function to perform smoke tests
perform_smoke_tests() {
    print_status "Performing smoke tests..."
    
    local errors=0
    
    # Get Load Balancer URL
    local lb_hostname=$(kubectl get ingress -n $NAMESPACE -o jsonpath='{.items[0].status.loadBalancer.ingress[0].hostname}' 2>/dev/null || echo "")
    
    if [ -z "$lb_hostname" ]; then
        print_error "Cannot perform smoke tests - Load Balancer hostname not available"
        return 1
    fi
    
    local base_url="https://$lb_hostname"
    
    # Test health endpoint
    print_status "Testing health endpoint..."
    if curl -s --max-time 30 "$base_url/health" | grep -q "ok"; then
        print_success "Health endpoint is responding"
    else
        print_error "Health endpoint is not responding"
        ((errors++))
    fi
    
    # Test REST API endpoint
    print_status "Testing REST API endpoint..."
    local rest_response=$(curl -s --max-time 30 -w "%{http_code}" -o /dev/null "$base_url/rest/v1/")
    if [ "$rest_response" = "200" ] || [ "$rest_response" = "401" ]; then
        print_success "REST API endpoint is responding (HTTP $rest_response)"
    else
        print_error "REST API endpoint is not responding properly (HTTP $rest_response)"
        ((errors++))
    fi
    
    # Test Studio access
    print_status "Testing Supabase Studio access..."
    local studio_response=$(curl -s --max-time 30 -w "%{http_code}" -o /dev/null "$base_url/studio")
    if [ "$studio_response" = "200" ] || [ "$studio_response" = "302" ]; then
        print_success "Supabase Studio is accessible (HTTP $studio_response)"
    else
        print_error "Supabase Studio is not accessible (HTTP $studio_response)"
        ((errors++))
    fi
    
    return $errors
}

# Function to generate verification report
generate_report() {
    local infrastructure_errors=$1
    local kubernetes_errors=$2
    local external_secrets_errors=$3
    local supabase_errors=$4
    local ingress_errors=$5
    local smoke_test_errors=$6
    
    local total_errors=$((infrastructure_errors + kubernetes_errors + external_secrets_errors + supabase_errors + ingress_errors + smoke_test_errors))
    
    echo ""
    echo "=========================================="
    echo "         VERIFICATION REPORT"
    echo "=========================================="
    echo "Infrastructure:    $([ $infrastructure_errors -eq 0 ] && echo "✅ PASS" || echo "❌ FAIL ($infrastructure_errors errors)")"
    echo "Kubernetes:        $([ $kubernetes_errors -eq 0 ] && echo "✅ PASS" || echo "❌ FAIL ($kubernetes_errors errors)")"
    echo "External Secrets:  $([ $external_secrets_errors -eq 0 ] && echo "✅ PASS" || echo "❌ FAIL ($external_secrets_errors errors)")"
    echo "Supabase:          $([ $supabase_errors -eq 0 ] && echo "✅ PASS" || echo "❌ FAIL ($supabase_errors errors)")"
    echo "Ingress/LB:        $([ $ingress_errors -eq 0 ] && echo "✅ PASS" || echo "❌ FAIL ($ingress_errors errors)")"
    echo "Smoke Tests:       $([ $smoke_test_errors -eq 0 ] && echo "✅ PASS" || echo "❌ FAIL ($smoke_test_errors errors)")"
    echo "=========================================="
    echo "Total Errors: $total_errors"
    echo ""
    
    if [ $total_errors -eq 0 ]; then
        print_success "All verification checks passed! 🎉"
        print_status "Your Supabase deployment is ready to use."
        
        # Display connection information
        local lb_hostname=$(kubectl get ingress -n $NAMESPACE -o jsonpath='{.items[0].status.loadBalancer.ingress[0].hostname}' 2>/dev/null || echo "Not available")
        echo ""
        echo "Connection Information:"
        echo "- Supabase Studio: https://$lb_hostname/studio"
        echo "- API Base URL: https://$lb_hostname"
        echo "- REST API: https://$lb_hostname/rest/v1/"
        echo "- Realtime API: wss://$lb_hostname/realtime/v1/websocket"
        echo ""
    else
        print_error "Verification completed with $total_errors errors."
        print_status "Please check the errors above and run the verification again."
        echo ""
        print_status "Common troubleshooting steps:"
        echo "1. Wait a few more minutes for all components to be ready"
        echo "2. Check pod logs: kubectl logs -n $NAMESPACE <pod-name>"
        echo "3. Check ingress status: kubectl describe ingress -n $NAMESPACE"
        echo "4. Check external secrets: kubectl describe externalsecret -n $NAMESPACE"
        echo ""
    fi
    
    return $total_errors
}

# Main verification function
main() {
    echo "=========================================="
    echo "    SUPABASE DEPLOYMENT VERIFICATION"
    echo "=========================================="
    echo ""
    
    # Run all verification steps
    verify_infrastructure
    local infrastructure_errors=$?
    
    verify_kubernetes
    local kubernetes_errors=$?
    
    verify_external_secrets
    local external_secrets_errors=$?
    
    verify_supabase
    local supabase_errors=$?
    
    verify_ingress
    local ingress_errors=$?
    
    perform_smoke_tests
    local smoke_test_errors=$?
    
    # Generate final report
    generate_report $infrastructure_errors $kubernetes_errors $external_secrets_errors $supabase_errors $ingress_errors $smoke_test_errors
    
    return $?
}

# Run main function
main "$@"