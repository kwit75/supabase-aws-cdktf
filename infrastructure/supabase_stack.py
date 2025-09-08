from constructs import Construct
from cdktf import TerraformStack, TerraformOutput, Fn
from cdktf_cdktf_provider_aws.provider import AwsProvider
from cdktf_cdktf_provider_kubernetes.provider import KubernetesProvider
from cdktf_cdktf_provider_helm.provider import HelmProvider
from cdktf_cdktf_provider_random.provider import RandomProvider
from cdktf_cdktf_provider_tls.provider import TlsProvider

from .networking import NetworkingConstruct
from .eks import EksConstruct
from .rds import RdsConstruct
from .s3 import S3Construct
from .secrets import SecretsManagerConstruct
from .iam import IamConstruct
from .kubernetes import KubernetesConstruct
from .production_supabase import ProductionSupabaseConstruct


class SupabaseStack(TerraformStack):
    def __init__(self, scope: Construct, id: str):
        super().__init__(scope, id)
        
        # Providers
        aws_provider = AwsProvider(
            self, "aws",
            region="us-east-1",
            default_tags=[{
                "tags": {
                    "Project": "supabase-aws",
                    "Environment": "production",
                    "ManagedBy": "cdktf"
                }
            }]
        )
        
        random_provider = RandomProvider(self, "random")
        tls_provider = TlsProvider(self, "tls")
        
        # Core infrastructure components
        self.networking = NetworkingConstruct(self, "networking")
        
        # Managed services
        self.rds = RdsConstruct(
            self, "rds",
            vpc_id=self.networking.vpc.id,
            private_subnet_ids=self.networking.private_subnet_ids,
            vpc_cidr_block=self.networking.vpc_cidr,
            rds_security_group_id=self.networking.rds_sg.id
        )
        
        self.s3 = S3Construct(self, "s3")
        
        self.secrets = SecretsManagerConstruct(
            self, "secrets",
            rds_endpoint=self.rds.db_endpoint,
            rds_password=self.rds.db_password.result,
            s3_bucket_name=self.s3.bucket_name
        )
        
        # Create IAM roles first
        self.iam = IamConstruct(self, "iam")
        
        # Create EKS cluster
        self.eks = EksConstruct(
            self, "eks",
            vpc_id=self.networking.vpc.id,
            private_subnet_ids=self.networking.private_subnet_ids,
            public_subnet_ids=self.networking.public_subnet_ids,
            node_group_role_arn=self.iam.eks_node_group_role_arn,
            cluster_role_arn=self.iam.eks_cluster_role_arn
        )
        
        # Add EKS cluster security group to RDS access
        self.networking.add_eks_cluster_to_rds_access(self.eks.cluster_security_group_id)
        
        # Add OIDC roles after EKS is created
        self.iam.create_oidc_roles(
            oidc_provider_arn=self.eks.oidc_provider_arn,
            oidc_provider_url=self.eks.oidc_provider_url
        )
        
        # Kubernetes and Helm providers
        kubernetes_provider = KubernetesProvider(
            self, "kubernetes",
            host=self.eks.cluster_endpoint,
            cluster_ca_certificate=Fn.base64decode(self.eks.cluster_ca_certificate),
            exec=[{
                "apiVersion": "client.authentication.k8s.io/v1beta1",
                "command": "aws",
                "args": [
                    "eks",
                    "get-token",
                    "--cluster-name",
                    self.eks.cluster_name,
                    "--region",
                    "us-east-1"
                ]
            }]
        )
        
        helm_provider = HelmProvider(
            self, "helm",
            kubernetes={
                "host": self.eks.cluster_endpoint,
                "cluster_ca_certificate": Fn.base64decode(self.eks.cluster_ca_certificate),
                "exec": {
                    "api_version": "client.authentication.k8s.io/v1beta1",
                    "command": "aws",
                    "args": [
                        "eks",
                        "get-token",
                        "--cluster-name",
                        self.eks.cluster_name,
                        "--region",
                        "us-east-1"
                    ]
                }
            }
        )
        
        # Deploy Kubernetes components (including metrics-server)
        self.kubernetes = KubernetesConstruct(
            self, "k8s_components",
            cluster_name=self.eks.cluster_name,
            external_secrets_role_arn=self.iam.external_secrets_role.arn,
            cluster_autoscaler_role_arn=self.iam.cluster_autoscaler_role.arn
        )
        
        # Deploy production-ready Supabase application
        self.production_supabase = ProductionSupabaseConstruct(
            self, "production_supabase",
            s3_bucket_name=self.s3.bucket_name,
            rds_endpoint=self.rds.db_endpoint,
            rds_password=self.rds.db_password.result,
            aws_lb_controller_role_arn=self.iam.aws_lb_controller_role.arn,
            external_secrets_role_arn=self.iam.external_secrets_role.arn,
            cluster_autoscaler_role_arn=self.iam.cluster_autoscaler_role.arn,
            vpc_id=self.networking.vpc.id
        )
        
        # Outputs
        TerraformOutput(
            self, "cluster_endpoint",
            value=self.eks.cluster_endpoint,
            description="EKS cluster endpoint"
        )
        
        TerraformOutput(
            self, "cluster_name",
            value=self.eks.cluster_name,
            description="EKS cluster name"
        )
        
        TerraformOutput(
            self, "rds_endpoint",
            value=self.rds.db_endpoint,
            description="RDS PostgreSQL endpoint",
            sensitive=True
        )
        
        TerraformOutput(
            self, "s3_bucket_name",
            value=self.s3.bucket_name,
            description="S3 bucket name for Supabase storage"
        )
        
        TerraformOutput(
            self, "vpc_id",
            value=self.networking.vpc.id,
            description="VPC ID for the infrastructure"
        )
        
        TerraformOutput(
            self, "aws_region",
            value="us-east-1",
            description="AWS region where infrastructure is deployed"
        )
        
        TerraformOutput(
            self, "supabase_namespace",
            value="supabase",
            description="Kubernetes namespace for Supabase services"
        )
