from constructs import Construct
from cdktf import Fn
from cdktf_cdktf_provider_aws.vpc import Vpc
from cdktf_cdktf_provider_aws.subnet import Subnet
from cdktf_cdktf_provider_aws.internet_gateway import InternetGateway
from cdktf_cdktf_provider_aws.nat_gateway import NatGateway
from cdktf_cdktf_provider_aws.eip import Eip
from cdktf_cdktf_provider_aws.route_table import RouteTable
from cdktf_cdktf_provider_aws.route import Route
from cdktf_cdktf_provider_aws.route_table_association import RouteTableAssociation
from cdktf_cdktf_provider_aws.security_group import SecurityGroup
from cdktf_cdktf_provider_aws.security_group_rule import SecurityGroupRule
from cdktf_cdktf_provider_aws.data_aws_availability_zones import DataAwsAvailabilityZones


class NetworkingConstruct(Construct):
    def __init__(self, scope: Construct, id: str):
        super().__init__(scope, id)
        
        # Get availability zones
        self.azs = DataAwsAvailabilityZones(
            self, "azs",
            state="available"
        )
        
        # VPC
        self.vpc_cidr = "10.0.0.0/16"
        self.vpc = Vpc(
            self, "vpc",
            cidr_block=self.vpc_cidr,
            enable_dns_hostnames=True,
            enable_dns_support=True,
            tags={
                "Name": "supabase-vpc",
                "kubernetes.io/role/elb": "1"
            }
        )
        
        # Internet Gateway
        self.igw = InternetGateway(
            self, "igw",
            vpc_id=self.vpc.id,
            tags={
                "Name": "supabase-igw"
            }
        )
        
        # Public subnets (2 AZs for HA)
        self.public_subnets = []
        self.public_subnet_ids = []
        public_cidrs = ["10.0.1.0/24", "10.0.2.0/24"]
        
        for i, cidr in enumerate(public_cidrs):
            subnet = Subnet(
                self, f"public_subnet_{i}",
                vpc_id=self.vpc.id,
                cidr_block=cidr,
                availability_zone=Fn.element(self.azs.names, i),
                map_public_ip_on_launch=True,
                tags={
                    "Name": f"supabase-public-subnet-{i+1}",
                    "kubernetes.io/role/elb": "1",
                    "kubernetes.io/cluster/supabase-eks": "shared"
                }
            )
            self.public_subnets.append(subnet)
            self.public_subnet_ids.append(subnet.id)
        
        # Private subnets (2 AZs for HA)
        self.private_subnets = []
        self.private_subnet_ids = []
        private_cidrs = ["10.0.10.0/24", "10.0.20.0/24"]
        
        for i, cidr in enumerate(private_cidrs):
            subnet = Subnet(
                self, f"private_subnet_{i}",
                vpc_id=self.vpc.id,
                cidr_block=cidr,
                availability_zone=Fn.element(self.azs.names, i),
                tags={
                    "Name": f"supabase-private-subnet-{i+1}",
                    "kubernetes.io/role/internal-elb": "1",
                    "kubernetes.io/cluster/supabase-eks": "owned"
                }
            )
            self.private_subnets.append(subnet)
            self.private_subnet_ids.append(subnet.id)
        
        # Database subnets (2 AZs for HA)
        self.db_subnets = []
        self.db_subnet_ids = []
        db_cidrs = ["10.0.30.0/24", "10.0.40.0/24"]
        
        for i, cidr in enumerate(db_cidrs):
            subnet = Subnet(
                self, f"db_subnet_{i}",
                vpc_id=self.vpc.id,
                cidr_block=cidr,
                availability_zone=Fn.element(self.azs.names, i),
                tags={
                    "Name": f"supabase-db-subnet-{i+1}",
                    "Type": "database"
                }
            )
            self.db_subnets.append(subnet)
            self.db_subnet_ids.append(subnet.id)
        
        # Elastic IPs for NAT Gateways
        self.nat_eips = []
        for i in range(2):
            eip = Eip(
                self, f"nat_eip_{i}",
                domain="vpc",
                depends_on=[self.igw],
                tags={
                    "Name": f"supabase-nat-eip-{i+1}"
                }
            )
            self.nat_eips.append(eip)
        
        # NAT Gateways (one per AZ for HA)
        self.nat_gateways = []
        for i in range(2):
            nat_gw = NatGateway(
                self, f"nat_gateway_{i}",
                allocation_id=self.nat_eips[i].id,
                subnet_id=self.public_subnets[i].id,
                depends_on=[self.igw],
                tags={
                    "Name": f"supabase-nat-gw-{i+1}"
                }
            )
            self.nat_gateways.append(nat_gw)
        
        # Route tables
        # Public route table
        self.public_rt = RouteTable(
            self, "public_rt",
            vpc_id=self.vpc.id,
            tags={
                "Name": "supabase-public-rt"
            }
        )
        
        Route(
            self, "public_route",
            route_table_id=self.public_rt.id,
            destination_cidr_block="0.0.0.0/0",
            gateway_id=self.igw.id
        )
        
        # Associate public subnets with public route table
        for i, subnet in enumerate(self.public_subnets):
            RouteTableAssociation(
                self, f"public_rt_association_{i}",
                subnet_id=subnet.id,
                route_table_id=self.public_rt.id
            )
        
        # Private route tables (one per AZ)
        self.private_rts = []
        for i in range(2):
            rt = RouteTable(
                self, f"private_rt_{i}",
                vpc_id=self.vpc.id,
                tags={
                    "Name": f"supabase-private-rt-{i+1}"
                }
            )
            
            Route(
                self, f"private_route_{i}",
                route_table_id=rt.id,
                destination_cidr_block="0.0.0.0/0",
                nat_gateway_id=self.nat_gateways[i].id
            )
            
            RouteTableAssociation(
                self, f"private_rt_association_{i}",
                subnet_id=self.private_subnets[i].id,
                route_table_id=rt.id
            )
            
            self.private_rts.append(rt)
        
        # Database route table (no internet access)
        self.db_rt = RouteTable(
            self, "db_rt",
            vpc_id=self.vpc.id,
            tags={
                "Name": "supabase-db-rt"
            }
        )
        
        for i, subnet in enumerate(self.db_subnets):
            RouteTableAssociation(
                self, f"db_rt_association_{i}",
                subnet_id=subnet.id,
                route_table_id=self.db_rt.id
            )
        
        # Security Groups
        self.create_security_groups()
    
    def create_security_groups(self):
        # EKS Control Plane Security Group
        self.eks_control_plane_sg = SecurityGroup(
            self, "eks_control_plane_sg",
            name="supabase-eks-control-plane-sg",
            description="Security group for EKS control plane",
            vpc_id=self.vpc.id,
            ingress=[{
                "cidrBlocks": [self.vpc_cidr],
                "description": "HTTPS from VPC",
                "fromPort": 443,
                "protocol": "tcp",
                "toPort": 443
            }],
            egress=[{
                "cidrBlocks": ["0.0.0.0/0"],
                "description": "All outbound traffic",
                "fromPort": 0,
                "protocol": "-1",
                "toPort": 0
            }],
            tags={
                "Name": "supabase-eks-control-plane-sg"
            }
        )
        
        # EKS Node Group Security Group
        self.eks_node_sg = SecurityGroup(
            self, "eks_node_sg",
            name="supabase-eks-node-sg",
            description="Security group for EKS node group",
            vpc_id=self.vpc.id,
            ingress=[
                {
                    "description": "All traffic from self",
                    "fromPort": 0,
                    "protocol": "tcp",
                    "selfAttribute": True,
                    "toPort": 65535
                },
                {
                    "description": "All traffic from control plane",
                    "fromPort": 1025,
                    "protocol": "tcp",
                    "securityGroups": [self.eks_control_plane_sg.id],
                    "toPort": 65535
                }
            ],
            egress=[{
                "cidrBlocks": ["0.0.0.0/0"],
                "description": "All outbound traffic",
                "fromPort": 0,
                "protocol": "-1",
                "toPort": 0
            }],
            tags={
                "Name": "supabase-eks-node-sg"
            }
        )
        
        # RDS Security Group
        self.rds_sg = SecurityGroup(
            self, "rds_sg",
            name="supabase-rds-sg",
            description="Security group for RDS PostgreSQL",
            vpc_id=self.vpc.id,
            ingress=[{
                "description": "PostgreSQL from EKS nodes",
                "fromPort": 5432,
                "protocol": "tcp",
                "securityGroups": [self.eks_node_sg.id],
                "toPort": 5432
            }],
            tags={
                "Name": "supabase-rds-sg"
            }
        )
    
    def add_eks_cluster_to_rds_access(self, eks_cluster_security_group_id: str):
        """Add security group rule to allow EKS cluster security group to access RDS"""
        SecurityGroupRule(
            self, "rds_eks_cluster_rule",
            type="ingress",
            from_port=5432,
            to_port=5432,
            protocol="tcp",
            security_group_id=self.rds_sg.id,
            source_security_group_id=eks_cluster_security_group_id,
            description="PostgreSQL from EKS cluster security group"
        )
