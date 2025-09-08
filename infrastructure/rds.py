from constructs import Construct
from cdktf_cdktf_provider_aws.db_subnet_group import DbSubnetGroup
from cdktf_cdktf_provider_aws.rds_cluster_parameter_group import RdsClusterParameterGroup
from cdktf_cdktf_provider_aws.rds_cluster import RdsCluster
from cdktf_cdktf_provider_aws.rds_cluster_instance import RdsClusterInstance
from cdktf_cdktf_provider_random.password import Password


class RdsConstruct(Construct):
    def __init__(self, scope: Construct, id: str,
                 vpc_id: str, private_subnet_ids: list, vpc_cidr_block: str,
                 rds_security_group_id: str):
        super().__init__(scope, id)
        
        self.vpc_id = vpc_id
        self.private_subnet_ids = private_subnet_ids
        self.vpc_cidr_block = vpc_cidr_block
        self.rds_security_group_id = rds_security_group_id
        
        self.create_subnet_group()
        self.create_parameter_group()
        self.create_rds_cluster()
        self.create_cluster_instances()
    
    def create_subnet_group(self):
        # DB Subnet Group
        self.db_subnet_group = DbSubnetGroup(
            self, "db_subnet_group",
            name="supabase-db-subnet-group",
            subnet_ids=self.private_subnet_ids,
            tags={
                "Name": "supabase-db-subnet-group"
            }
        )
    
    def create_parameter_group(self):
        # RDS Cluster Parameter Group for PostgreSQL optimization
        self.db_parameter_group = RdsClusterParameterGroup(
            self, "db_parameter_group", 
            family="aurora-postgresql15",
            name="supabase-cluster-pg-params",
            description="Cluster parameter group for Supabase PostgreSQL",
            parameter=[
                {
                    "name": "shared_preload_libraries",
                    "value": "pg_stat_statements"
                },
                {
                    "name": "log_min_duration_statement",
                    "value": "1000"
                }
            ],
            tags={
                "Name": "supabase-pg-parameter-group"
            }
        )
    
    def create_rds_cluster(self):
        # Generate a strong random password
        self.db_password = Password(
            self, "db_password",
            length=32,
            special=True
        )
        
        # Aurora PostgreSQL Cluster
        self.db_cluster = RdsCluster(
            self, "db_cluster",
            cluster_identifier="supabase-postgres",
            engine="aurora-postgresql",
            engine_version="15.10",
            engine_mode="provisioned",
            
            # Database configuration
            database_name="postgres",
            master_username="postgres", 
            master_password=self.db_password.result,
            port=5432,
            
            # Networking
            db_subnet_group_name=self.db_subnet_group.name,
            vpc_security_group_ids=[self.rds_security_group_id],
            
            # High Availability and Performance
            backup_retention_period=7,
            preferred_backup_window="03:00-04:00",
            preferred_maintenance_window="sun:04:00-sun:05:00",
            
            # Storage
            storage_encrypted=True,
            
            # Performance insights
            performance_insights_enabled=True,
            performance_insights_retention_period=7,
            
            # Logging
            enabled_cloudwatch_logs_exports=["postgresql"],
            
            # Parameter group
            db_cluster_parameter_group_name=self.db_parameter_group.name,
            
            # Deletion protection (enable for production)
            deletion_protection=False,  # Set to true for production
            skip_final_snapshot=True,   # Set to false for production
            
            # Copy tags to snapshots
            copy_tags_to_snapshot=True,
            
            tags={
                "Name": "supabase-postgres-cluster",
                "Environment": "production"
            }
        )
        
        self.db_endpoint = self.db_cluster.endpoint
        self.db_reader_endpoint = self.db_cluster.reader_endpoint
    
    def create_cluster_instances(self):
        # Primary instance
        self.primary_instance = RdsClusterInstance(
            self, "primary_instance",
            identifier="supabase-postgres-primary",
            cluster_identifier=self.db_cluster.id,
            instance_class="db.r6g.large",  # Graviton2 instance for better price/performance
            engine=self.db_cluster.engine,
            engine_version=self.db_cluster.engine_version,
            
            # Performance monitoring
            performance_insights_enabled=True,
            monitoring_interval=0,
            
            tags={
                "Name": "supabase-postgres-primary",
                "Role": "primary"
            }
        )
        
        # Read replica instance for high availability
        self.replica_instance = RdsClusterInstance(
            self, "replica_instance", 
            identifier="supabase-postgres-replica",
            cluster_identifier=self.db_cluster.id,
            instance_class="db.r6g.large",
            engine=self.db_cluster.engine,
            engine_version=self.db_cluster.engine_version,
            
            # Performance monitoring
            performance_insights_enabled=True,
            monitoring_interval=0,
            
            tags={
                "Name": "supabase-postgres-replica",
                "Role": "replica"
            }
        )
