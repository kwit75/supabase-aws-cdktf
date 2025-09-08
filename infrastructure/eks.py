from constructs import Construct
from cdktf_cdktf_provider_aws.eks_cluster import EksCluster
from cdktf_cdktf_provider_aws.eks_node_group import EksNodeGroup
from cdktf_cdktf_provider_aws.eks_addon import EksAddon
from cdktf_cdktf_provider_aws.data_aws_caller_identity import DataAwsCallerIdentity
from cdktf_cdktf_provider_aws.iam_openid_connect_provider import IamOpenidConnectProvider
from cdktf_cdktf_provider_tls.data_tls_certificate import DataTlsCertificate


class EksConstruct(Construct):
    def __init__(self, scope: Construct, id: str, 
                 vpc_id: str, private_subnet_ids: list, public_subnet_ids: list,
                 cluster_role_arn: str, node_group_role_arn: str):
        super().__init__(scope, id)
        
        self.vpc_id = vpc_id
        self.private_subnet_ids = private_subnet_ids
        self.public_subnet_ids = public_subnet_ids
        self.cluster_role_arn = cluster_role_arn
        self.node_group_role_arn = node_group_role_arn
        
        # Get current AWS account ID
        self.current = DataAwsCallerIdentity(self, "current")
        
        self.create_eks_cluster()
        self.create_node_group()
        self.create_addons()
        self.create_oidc_provider()
    
    def create_eks_cluster(self):
        # EKS Cluster
        self.cluster = EksCluster(
            self, "cluster",
            name="supabase-eks",
            role_arn=self.cluster_role_arn,
            version="1.28",
            
            vpc_config={
                "subnet_ids": self.private_subnet_ids + self.public_subnet_ids,
                "endpoint_private_access": True,
                "endpoint_public_access": True,
                "public_access_cidrs": ["0.0.0.0/0"],  # Restrict this in production
                "security_group_ids": []
            },
            
            # Enable logging
            enabled_cluster_log_types=[
                "api", "audit", "authenticator", "controllerManager", "scheduler"
            ],
            
            tags={
                "Name": "supabase-eks-cluster"
            }
        )
        
        self.cluster_name = self.cluster.name
        self.cluster_endpoint = self.cluster.endpoint
        self.cluster_security_group_id = self.cluster.vpc_config.cluster_security_group_id
        # Access nested list attributes via generated list accessors
        self.cluster_ca_certificate = self.cluster.certificate_authority.get(0).data
        self.cluster_oidc_issuer_url = self.cluster.identity.get(0).oidc.get(0).issuer
    
    def create_node_group(self):
        # EKS Node Group
        self.node_group = EksNodeGroup(
            self, "node_group",
            cluster_name=self.cluster.name,
            node_group_name="supabase-node-group",
            node_role_arn=self.node_group_role_arn,
            subnet_ids=self.private_subnet_ids,  # Use private subnets for nodes
            
            # Instance configuration
            instance_types=["t3.medium"],
            capacity_type="ON_DEMAND",
            ami_type="AL2_x86_64",
            
            # Scaling configuration
            scaling_config={
                "desired_size": 3,
                "max_size": 10,
                "min_size": 2
            },
            
            # Update configuration
            update_config={
                "max_unavailable": 1
            },
            
            tags={
                "Name": "supabase-eks-node-group",
                "k8s.io/cluster-autoscaler/enabled": "true",
                "k8s.io/cluster-autoscaler/supabase-eks": "owned"
            },
            
            # Ensure cluster is created first
            depends_on=[self.cluster]
        )
    
    def create_addons(self):
        # Essential EKS Add-ons
        addons = [
            {
                "name": "vpc-cni",
                "version": "v1.15.1-eksbuild.1"
            },
            {
                "name": "coredns", 
                "version": "v1.10.1-eksbuild.4"
            },
            {
                "name": "kube-proxy",
                "version": "v1.28.2-eksbuild.2"
            },
            {
                "name": "aws-ebs-csi-driver",
                "version": "v1.24.0-eksbuild.1"
            }
        ]
        
        for i, addon in enumerate(addons):
            EksAddon(
                self, f"addon_{addon['name'].replace('-', '_')}",
                cluster_name=self.cluster.name,
                addon_name=addon["name"],
                addon_version=addon["version"],
                tags={
                    "Name": f"supabase-eks-addon-{addon['name']}"
                },
                depends_on=[self.node_group]
            )
    
    def create_oidc_provider(self):
        # Get the TLS certificate for the OIDC provider
        self.oidc_tls_cert = DataTlsCertificate(
            self, "oidc_tls_cert",
            url=self.cluster_oidc_issuer_url
        )
        
        # Create OIDC Identity Provider
        self.oidc_provider = IamOpenidConnectProvider(
            self, "oidc_provider",
            client_id_list=["sts.amazonaws.com"],
            thumbprint_list=[self.oidc_tls_cert.certificates.get(0).sha1_fingerprint],
            url=self.cluster_oidc_issuer_url,
            tags={
                "Name": "supabase-eks-oidc-provider"
            }
        )
        
        # Export OIDC provider properties for IAM roles
        self.oidc_provider_arn = self.oidc_provider.arn
        self.oidc_provider_url = self.cluster_oidc_issuer_url.replace("https://", "")
