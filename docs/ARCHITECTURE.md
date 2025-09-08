# Architecture Documentation

## Overview

This document provides detailed architectural information for the Supabase on AWS deployment using CDKTF.

## AWS Services Used

### Core Infrastructure
- **Amazon VPC**: Provides network isolation with public/private subnet architecture
- **Amazon EKS**: Managed Kubernetes service for container orchestration
- **Amazon RDS Aurora**: Managed PostgreSQL database with multi-AZ high availability
- **Amazon S3**: Object storage for Supabase file uploads and static assets
- **AWS Secrets Manager**: Centralized secrets management
- **AWS Application Load Balancer**: Layer 7 load balancing with SSL termination

### Supporting Services
- **Amazon CloudWatch**: Monitoring, logging, and observability
- **AWS IAM**: Identity and access management with least privilege principles
- **Amazon Route 53**: DNS management (optional)
- **AWS Certificate Manager**: SSL/TLS certificate management (optional)

## Network Architecture

### VPC Design
```
CIDR: 10.0.0.0/16

Public Subnets (for NAT Gateways and Load Balancers):
- us-west-2a: 10.0.1.0/24
- us-west-2b: 10.0.2.0/24

Private Subnets (for EKS worker nodes):
- us-west-2a: 10.0.10.0/24
- us-west-2b: 10.0.20.0/24

Database Subnets (for RDS):
- us-west-2a: 10.0.30.0/24
- us-west-2b: 10.0.40.0/24
```

### Security Groups

#### EKS Control Plane Security Group
- Inbound: HTTPS (443) from VPC CIDR
- Outbound: All traffic

#### EKS Node Group Security Group  
- Inbound: All traffic from self, high ports from control plane
- Outbound: All traffic

#### RDS Security Group
- Inbound: PostgreSQL (5432) from EKS nodes only
- Outbound: None

## Kubernetes Architecture

### Namespace Organization
- `supabase`: Main Supabase application components
- `external-secrets-system`: External Secrets Operator
- `kube-system`: System components (AWS Load Balancer Controller, Cluster Autoscaler)

### Component Layout

#### Supabase Components
- **Studio**: Supabase dashboard (2 replicas)
- **Kong**: API Gateway (2 replicas)
- **Auth (GoTrue)**: Authentication service (2 replicas)
- **REST (PostgREST)**: REST API service (3 replicas)
- **Realtime**: WebSocket service (2 replicas)
- **Storage**: File storage API (2 replicas)
- **Meta**: Database introspection API (2 replicas)

#### Infrastructure Components
- **External Secrets Operator**: Syncs AWS Secrets Manager to K8s secrets
- **AWS Load Balancer Controller**: Manages ALB creation
- **Cluster Autoscaler**: Scales node groups based on demand

## Security Architecture

### Defense in Depth

1. **Network Layer**
   - VPC isolation
   - Private subnets for compute workloads
   - Security groups with minimal access
   - NACLs for additional network filtering

2. **Application Layer**
   - Pod security contexts
   - Network policies
   - Service mesh (future enhancement)

3. **Data Layer**
   - Encryption at rest (RDS, S3)
   - Encryption in transit (TLS everywhere)
   - Secrets management via AWS Secrets Manager

### Identity and Access Management

#### IRSA (IAM Roles for Service Accounts)
- External Secrets Operator role: Access to Secrets Manager
- AWS Load Balancer Controller role: ALB management permissions
- Cluster Autoscaler role: ASG management permissions

#### Least Privilege Principles
- Service-specific IAM roles
- Minimal required permissions
- Regular access review

## Scalability Architecture

### Horizontal Scaling
- **HPA**: Scales pods based on CPU/memory metrics
- **Cluster Autoscaler**: Scales nodes based on pod scheduling needs
- **Load Balancer**: Distributes traffic across healthy instances

### Vertical Scaling
- **Database**: Aurora supports instance class changes
- **Nodes**: Can change instance types in node groups
- **Storage**: S3 and Aurora storage scale automatically

### Performance Optimization
- **Graviton2 Instances**: Better price/performance ratio
- **Multi-AZ Deployment**: Reduced latency with local resources
- **Connection Pooling**: Efficient database connection management

## High Availability Design

### Multi-AZ Deployment
- All components deployed across 2 availability zones
- Database primary/replica in different AZs
- NAT Gateways in each AZ for redundancy

### Failure Modes and Recovery
- **Node Failure**: Pods reschedule automatically
- **AZ Failure**: Traffic shifts to healthy AZ
- **Database Failure**: Aurora automatic failover
- **Load Balancer Failure**: AWS handles ALB redundancy

## Monitoring and Observability

### Metrics Collection
- **CloudWatch Container Insights**: EKS cluster metrics
- **Aurora Performance Insights**: Database performance
- **Application Load Balancer Metrics**: Traffic and latency

### Logging Strategy
- **EKS Control Plane Logs**: API server, audit, authenticator
- **Application Logs**: Via CloudWatch Logs
- **System Logs**: Node and system component logs

### Alerting (Future Enhancement)
- High error rates
- Resource exhaustion
- Database connection issues
- Certificate expiration

## Disaster Recovery

### Backup Strategy
- **RDS Automated Backups**: 7-day retention with point-in-time recovery
- **S3 Cross-Region Replication**: Optional for critical data
- **Configuration Backup**: CDKTF state and Kubernetes manifests

### Recovery Procedures
- **Infrastructure**: Re-deploy via CDKTF
- **Database**: Restore from automated backup or snapshot
- **Application State**: Redeploy via Helm charts

## Cost Optimization

### Current Optimizations
- **Graviton2 Instances**: 20% better price/performance
- **Spot Instances**: Future enhancement for non-critical workloads
- **Right-Sizing**: Appropriate instance sizes for workloads

### Future Optimizations
- **Reserved Instances**: For predictable workloads
- **S3 Intelligent Tiering**: Automatic storage class optimization
- **Database Optimization**: Query performance tuning

## Compliance and Governance

### Security Controls
- **Encryption**: All data encrypted at rest and in transit
- **Access Logging**: CloudTrail for API calls
- **Network Monitoring**: VPC Flow Logs
- **Vulnerability Scanning**: Container image scanning

### Operational Controls
- **Change Management**: Infrastructure as Code
- **Configuration Management**: Helm charts and GitOps
- **Backup and Recovery**: Automated backup procedures
- **Incident Response**: Monitoring and alerting procedures