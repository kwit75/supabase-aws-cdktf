from constructs import Construct
from cdktf_cdktf_provider_helm.release import Release
from cdktf_cdktf_provider_kubernetes.namespace import Namespace
from cdktf_cdktf_provider_kubernetes.service_account import ServiceAccount
from cdktf_cdktf_provider_kubernetes.secret import Secret
from cdktf_cdktf_provider_kubernetes.config_map import ConfigMap
from cdktf_cdktf_provider_kubernetes.horizontal_pod_autoscaler_v2 import HorizontalPodAutoscalerV2
from cdktf_cdktf_provider_kubernetes.ingress_v1 import IngressV1
from cdktf_cdktf_provider_kubernetes.storage_class import StorageClass
from cdktf_cdktf_provider_kubernetes.manifest import Manifest
import json
import base64
import os


class ProductionSupabaseConstruct(Construct):
    def __init__(self, scope: Construct, id: str,
                 s3_bucket_name: str,
                 rds_endpoint: str,
                 rds_password: str,
                 aws_lb_controller_role_arn: str,
                 external_secrets_role_arn: str,
                 cluster_autoscaler_role_arn: str,
                 vpc_id: str):
        super().__init__(scope, id)
        
        self.s3_bucket_name = s3_bucket_name
        self.rds_endpoint = rds_endpoint
        self.rds_password = rds_password
        self.aws_lb_controller_role_arn = aws_lb_controller_role_arn
        self.external_secrets_role_arn = external_secrets_role_arn
        self.cluster_autoscaler_role_arn = cluster_autoscaler_role_arn
        self.vpc_id = vpc_id
        
        # Check if we should create External Secrets manifests
        # Set ENABLE_EXTERNAL_SECRETS=true for phase 2 deployment
        self.enable_external_secrets = os.environ.get('ENABLE_EXTERNAL_SECRETS', 'false').lower() == 'true'
        
        # Deploy in sequence for proper single-pass deployment
        self.setup_infrastructure_components()
        self.deploy_external_secrets_operator()
        
        # Only create External Secrets manifests if explicitly enabled
        if self.enable_external_secrets:
            print("Phase 2: Creating External Secrets manifests (CRDs should now be available)")
            self.setup_secrets_management()
        else:
            print("Phase 1: Skipping External Secrets manifests (CRDs not yet installed)")
            
        self.deploy_supabase_with_helm()
        self.configure_horizontal_pod_autoscalers()
        # Temporarily disabled ingress - configure manually after deployment
        # self.setup_ingress()
    
    def setup_infrastructure_components(self):
        """Set up AWS Load Balancer Controller and Cluster Autoscaler"""
        # Create namespace for AWS Load Balancer Controller
        self.aws_lb_namespace = Namespace(
            self, "aws_lb_namespace",
            metadata={
                "name": "aws-load-balancer-controller"
            }
        )
        
        # Create namespace for Supabase
        self.supabase_namespace = Namespace(
            self, "supabase_namespace",
            metadata={
                "name": "supabase"
            }
        )
        
        # Deploy AWS Load Balancer Controller
        self.aws_lb_controller = Release(
            self, "aws_lb_controller",
            name="aws-load-balancer-controller",
            repository="https://aws.github.io/eks-charts",
            chart="aws-load-balancer-controller",
            version="1.6.2",
            namespace="aws-load-balancer-controller",
            create_namespace=False,
            values=[json.dumps({
                "clusterName": "supabase-eks",
                "serviceAccount": {
                    "create": True,
                    "name": "aws-load-balancer-controller",
                    "annotations": {
                        "eks.amazonaws.com/role-arn": self.aws_lb_controller_role_arn
                    }
                },
                "region": "us-east-1",
                "vpcId": self.vpc_id,
                "podDisruptionBudget": {
                    "maxUnavailable": 1
                }
            })],
            depends_on=[self.aws_lb_namespace]
        )
        
        # Deploy Cluster Autoscaler
        self.cluster_autoscaler_service_account = ServiceAccount(
            self, "cluster_autoscaler_service_account",
            metadata={
                "name": "cluster-autoscaler",
                "namespace": "kube-system",
                "annotations": {
                    "eks.amazonaws.com/role-arn": self.cluster_autoscaler_role_arn
                }
            }
        )
        
        self.cluster_autoscaler = Release(
            self, "cluster_autoscaler",
            name="cluster-autoscaler",
            repository="https://kubernetes.github.io/autoscaler",
            chart="cluster-autoscaler",
            version="9.29.1",
            namespace="kube-system",
            create_namespace=False,
            values=[json.dumps({
                "autoDiscovery": {
                    "clusterName": "supabase-eks",
                    "enabled": True
                },
                "awsRegion": "us-east-1",
                "serviceAccount": {
                    "create": False,
                    "name": "cluster-autoscaler"
                },
                "extraArgs": {
                    "scale-down-enabled": True,
                    "scale-down-delay-after-add": "2m",
                    "scale-down-unneeded-time": "2m",
                    "scale-down-utilization-threshold": "0.5"
                },
                "podDisruptionBudget": {
                    "maxUnavailable": 1
                }
            })],
            depends_on=[self.cluster_autoscaler_service_account]
        )
    
    def deploy_external_secrets_operator(self):
        """Deploy External Secrets Operator for secure secrets management"""
        # Create namespace for External Secrets
        self.external_secrets_namespace = Namespace(
            self, "external_secrets_namespace",
            metadata={
                "name": "external-secrets-system"
            }
        )
        
        # Create service account for External Secrets
        self.external_secrets_service_account = ServiceAccount(
            self, "external_secrets_service_account",
            metadata={
                "name": "external-secrets",
                "namespace": "external-secrets-system",
                "annotations": {
                    "eks.amazonaws.com/role-arn": self.external_secrets_role_arn
                }
            },
            depends_on=[self.external_secrets_namespace]
        )
        
        # Deploy External Secrets Operator
        self.external_secrets_operator = Release(
            self, "external_secrets_operator",
            name="external-secrets",
            repository="https://charts.external-secrets.io",
            chart="external-secrets",
            version="0.9.11",
            namespace="external-secrets-system",
            create_namespace=False,
            values=[json.dumps({
                "installCRDs": True,
                "serviceAccount": {
                    "create": False,
                    "name": "external-secrets"
                },
                "securityContext": {
                    "fsGroup": 65534
                },
                "resources": {
                    "requests": {
                        "cpu": "100m",
                        "memory": "128Mi"
                    },
                    "limits": {
                        "cpu": "500m",
                        "memory": "256Mi"
                    }
                },
                "podDisruptionBudget": {
                    "enabled": True,
                    "minAvailable": 1
                }
            })],
            depends_on=[self.external_secrets_service_account]
        )
    
    def setup_secrets_management(self):
        """Set up secrets management with External Secrets Operator"""
        # Create Supabase namespace
        self.supabase_namespace = Namespace(
            self, "supabase_namespace",
            metadata={
                "name": "supabase",
                "labels": {
                    "name": "supabase"
                }
            }
        )
        
        # Create service account for External Secrets in supabase namespace
        self.supabase_external_secrets_sa = ServiceAccount(
            self, "supabase_external_secrets_sa",
            metadata={
                "name": "external-secrets",
                "namespace": "supabase",
                "annotations": {
                    "eks.amazonaws.com/role-arn": self.external_secrets_role_arn
                }
            },
            depends_on=[self.supabase_namespace]
        )
        
        # Create SecretStore for AWS Secrets Manager
        self.secret_store = Manifest(
            self, "secret_store",
            manifest={
                "apiVersion": "external-secrets.io/v1",
                "kind": "SecretStore",
                "metadata": {
                    "name": "aws-secrets-manager",
                    "namespace": "supabase"
                },
                "spec": {
                    "provider": {
                        "aws": {
                            "service": "SecretsManager",
                            "region": "us-east-1",
                            "auth": {
                                "jwt": {
                                    "serviceAccountRef": {
                                        "name": "external-secrets"
                                    }
                                }
                            }
                        }
                    }
                }
            },
            depends_on=[self.supabase_external_secrets_sa, self.external_secrets_operator]
        )
        
        # Create ExternalSecrets for Supabase components
        self.external_secret_db = Manifest(
            self, "external_secret_db",
            manifest={
                "apiVersion": "external-secrets.io/v1",
                "kind": "ExternalSecret",
                "metadata": {
                    "name": "supabase-db-secret",
                    "namespace": "supabase"
                },
                "spec": {
                    "refreshInterval": "1h",
                    "secretStoreRef": {
                        "name": "aws-secrets-manager",
                        "kind": "SecretStore"
                    },
                    "target": {
                        "name": "supabase-db",
                        "creationPolicy": "Owner",
                        "type": "Opaque"
                    },
                    "data": [{
                        "secretKey": "host",
                        "remoteRef": {
                            "key": "supabase/database",
                            "property": "host"
                        }
                    }, {
                        "secretKey": "password",
                        "remoteRef": {
                            "key": "supabase/database",
                            "property": "password"
                        }
                    }]
                }
            },
            depends_on=[self.secret_store]
        )
        
        self.external_secret_jwt = Manifest(
            self, "external_secret_jwt",
            manifest={
                "apiVersion": "external-secrets.io/v1",
                "kind": "ExternalSecret",
                "metadata": {
                    "name": "supabase-jwt-secret",
                    "namespace": "supabase"
                },
                "spec": {
                    "refreshInterval": "1h",
                    "secretStoreRef": {
                        "name": "aws-secrets-manager",
                        "kind": "SecretStore"
                    },
                    "target": {
                        "name": "supabase-jwt",
                        "creationPolicy": "Owner",
                        "type": "Opaque"
                    },
                    "data": [{
                        "secretKey": "jwt-secret",
                        "remoteRef": {
                            "key": "supabase/jwt-secret",
                            "property": "jwt-secret"
                        }
                    }]
                }
            },
            depends_on=[self.secret_store]
        )
        
        self.external_secret_api_keys = Manifest(
            self, "external_secret_api_keys",
            manifest={
                "apiVersion": "external-secrets.io/v1",
                "kind": "ExternalSecret",
                "metadata": {
                    "name": "supabase-api-keys",
                    "namespace": "supabase"
                },
                "spec": {
                    "refreshInterval": "1h",
                    "secretStoreRef": {
                        "name": "aws-secrets-manager",
                        "kind": "SecretStore"
                    },
                    "target": {
                        "name": "supabase-api-keys",
                        "creationPolicy": "Owner",
                        "type": "Opaque"
                    },
                    "data": [{
                        "secretKey": "anon-key",
                        "remoteRef": {
                            "key": "supabase/api-keys",
                            "property": "anon-key"
                        }
                    }, {
                        "secretKey": "service-role-key",
                        "remoteRef": {
                            "key": "supabase/api-keys",
                            "property": "service-role-key"
                        }
                    }]
                }
            },
            depends_on=[self.secret_store]
        )
    
    def deploy_supabase_with_helm(self):
        """Deploy Supabase using the community Helm chart with production configurations"""
        # Create storage class for high-performance storage
        self.supabase_storage_class = StorageClass(
            self, "supabase_storage_class",
            metadata={
                "name": "supabase-gp3"
            },
            storage_provisioner="ebs.csi.aws.com",
            parameters={
                "type": "gp3",
                "iops": "3000",
                "throughput": "125",
                "encrypted": "true"
            },
            volume_binding_mode="WaitForFirstConsumer",
            allow_volume_expansion=True
        )
        
        # Deploy Supabase using the community Helm chart
        self.supabase_helm = Release(
            self, "supabase_helm",
            name="supabase",
            chart="../../../supabase-kubernetes/charts/supabase",
            version="0.1.3",
            namespace="supabase",
            create_namespace=False,
            timeout=1800,  # 30 minutes timeout for complete deployment
            values=[json.dumps({
                # Global configuration
                "global": {
                    "storageClass": "supabase-gp3",
                    "labels": {
                        "app": "supabase",
                        "version": "production"
                    },
                    "db": {
                        "host": self.rds_endpoint,
                        "port": "5432",
                        "user": "postgres",
                        "password": self.rds_password,
                        "database": "postgres",
                        "ssl": "require"
                    }
                },
                
                # External Secrets configuration
                "externalSecrets": {
                    "enabled": True,
                    "roleArn": self.external_secrets_role_arn
                },
                
                # Database configuration (using external RDS)
                "postgresql": {
                    "enabled": False
                },
                
                # External database configuration
                "externalDatabase": {
                    "host": self.rds_endpoint,
                    "port": 5432,
                    "database": "postgres",
                    "username": "postgres",
                    "existingSecret": "supabase-db",
                    "existingSecretPasswordKey": "password"
                },
                
                # Kong API Gateway configuration
                "kong": {
                    "enabled": True,
                    "replicaCount": 2,
                    "image": {
                        "repository": "kong",
                        "tag": "2.8.1"
                    },
                    "resources": {
                        "requests": {
                            "cpu": "200m",
                            "memory": "256Mi"
                        },
                        "limits": {
                            "cpu": "1000m",
                            "memory": "1Gi"
                        }
                    },
                    "service": {
                        "type": "ClusterIP"
                    },
                    "environment": {
                        "KONG_DECLARATIVE_CONFIG": "/usr/local/kong/kong.yml",
                        "KONG_LOG_LEVEL": "info",
                        "KONG_DATABASE": "off"
                    },
                    "podDisruptionBudget": {
                        "enabled": True,
                        "minAvailable": 1
                    },
                    "autoscaling": {
                        "enabled": True,
                        "minReplicas": 2,
                        "maxReplicas": 8,
                        "targetCPUUtilizationPercentage": 70,
                        "targetMemoryUtilizationPercentage": 80
                    }
                },
                
                # Auth service configuration
                "auth": {
                    "enabled": True,
                    "replicaCount": 2,
                    "image": {
                        "repository": "supabase/gotrue",
                        "tag": "v2.143.0"
                    },
                    "resources": {
                        "requests": {
                            "cpu": "100m",
                            "memory": "128Mi"
                        },
                        "limits": {
                            "cpu": "500m",
                            "memory": "512Mi"
                        }
                    },
                    "environment": {
                        "API_EXTERNAL_URL": "http://example.com",
                        "GOTRUE_SITE_URL": "http://example.com",
                        "GOTRUE_EXTERNAL_EMAIL_ENABLED": "true",
                        "GOTRUE_MAILER_AUTOCONFIRM": "true",
                        "GOTRUE_SMTP_ADMIN_EMAIL": "your-mail@example.com",
                        "GOTRUE_SMTP_HOST": "smtp.example.com",
                        "GOTRUE_SMTP_PORT": "587",
                        "GOTRUE_SMTP_SENDER_NAME": "your-mail@example.com",
                        "DB_HOST": self.rds_endpoint,
                        "DB_PORT": "5432",
                        "DB_SSL": "disable",
                        "DB_DRIVER": "postgres"
                    },
                    "podDisruptionBudget": {
                        "enabled": True,
                        "minAvailable": 1
                    },
                    "autoscaling": {
                        "enabled": True,
                        "minReplicas": 2,
                        "maxReplicas": 8,
                        "targetCPUUtilizationPercentage": 70,
                        "targetMemoryUtilizationPercentage": 80
                    }
                },
                
                # REST API (PostgREST) configuration
                "rest": {
                    "enabled": True,
                    "replicaCount": 3,
                    "image": {
                        "repository": "postgrest/postgrest",
                        "tag": "v12.0.1"
                    },
                    "resources": {
                        "requests": {
                            "cpu": "100m",
                            "memory": "128Mi"
                        },
                        "limits": {
                            "cpu": "500m",
                            "memory": "512Mi"
                        }
                    },
                    "podDisruptionBudget": {
                        "enabled": True,
                        "minAvailable": 2
                    },
                    "autoscaling": {
                        "enabled": True,
                        "minReplicas": 3,
                        "maxReplicas": 12,
                        "targetCPUUtilizationPercentage": 70,
                        "targetMemoryUtilizationPercentage": 80
                    }
                },
                
                # Realtime service configuration
                "realtime": {
                    "enabled": True,
                    "replicaCount": 2,
                    "image": {
                        "repository": "supabase/realtime",
                        "tag": "v2.27.5"
                    },
                    "resources": {
                        "requests": {
                            "cpu": "100m",
                            "memory": "128Mi"
                        },
                        "limits": {
                            "cpu": "500m",
                            "memory": "512Mi"
                        }
                    },
                    "environment": {
                        "APP_NAME": "realtime",
                        "REALTIME_APP_NAME": "realtime",
                        "ERL_AFLAGS": "-kernel shell_history enabled",
                        "DB_HOST": self.rds_endpoint,
                        "DB_PORT": "5432",
                        "DB_SSL": "disable",
                        "DB_DRIVER": "postgres"
                    },
                    "podDisruptionBudget": {
                        "enabled": True,
                        "minAvailable": 1
                    }
                },
                
                # Storage service configuration
                "storage": {
                    "enabled": True,
                    "replicaCount": 2,
                    "image": {
                        "repository": "supabase/storage-api",
                        "tag": "v0.46.4"
                    },
                    "resources": {
                        "requests": {
                            "cpu": "100m",
                            "memory": "128Mi"
                        },
                        "limits": {
                            "cpu": "500m",
                            "memory": "512Mi"
                        }
                    },
                    "environment": {
                        "STORAGE_BACKEND": "s3",
                        "GLOBAL_S3_BUCKET": self.s3_bucket_name,
                        "AWS_DEFAULT_REGION": "us-east-1",
                        "DB_HOST": self.rds_endpoint,
                        "DB_PORT": "5432",
                        "DB_SSL": "disable",
                        "DB_DRIVER": "postgres"
                    },
                    "persistence": {
                        "enabled": False
                    },
                    "s3": {
                        "enabled": True,
                        "bucket": self.s3_bucket_name,
                        "region": "us-east-1"
                    },
                    "podDisruptionBudget": {
                        "enabled": True,
                        "minAvailable": 1
                    },
                    "autoscaling": {
                        "enabled": True,
                        "minReplicas": 2,
                        "maxReplicas": 6,
                        "targetCPUUtilizationPercentage": 70,
                        "targetMemoryUtilizationPercentage": 80
                    }
                },
                
                # Studio (Dashboard) configuration
                "studio": {
                    "enabled": True,
                    "replicaCount": 2,
                    "image": {
                        "repository": "supabase/studio",
                        "tag": "20240326-5e5586d"
                    },
                    "resources": {
                        "requests": {
                            "cpu": "100m",
                            "memory": "256Mi"
                        },
                        "limits": {
                            "cpu": "500m",
                            "memory": "1Gi"
                        }
                    },
                    "service": {
                        "type": "ClusterIP"
                    },
                    "podDisruptionBudget": {
                        "enabled": True,
                        "minAvailable": 1
                    }
                },
                
                # Meta service configuration
                "meta": {
                    "enabled": True,
                    "replicaCount": 1,
                    "image": {
                        "repository": "supabase/postgres-meta",
                        "tag": "v0.80.0"
                    },
                    "resources": {
                        "requests": {
                            "cpu": "100m",
                            "memory": "128Mi"
                        },
                        "limits": {
                            "cpu": "300m",
                            "memory": "256Mi"
                        }
                    }
                },
                
                # Analytics service configuration
                "analytics": {
                    "enabled": True,
                    "replicaCount": 1,
                    "image": {
                        "repository": "supabase/logflare",
                        "tag": "1.4.0"
                    },
                    "resources": {
                        "requests": {
                            "cpu": "100m",
                            "memory": "128Mi"
                        },
                        "limits": {
                            "cpu": "300m",
                            "memory": "256Mi"
                        }
                    },
                    "environment": {
                        "DB_HOST": self.rds_endpoint,
                        "DB_PORT": "5432",
                        "DB_SSL": "disable",
                        "DB_DRIVER": "postgres",
                        "DB_SCHEMA": "public",
                        "FEATURE_FLAG_OVERRIDE": "",
                        "NODE_NAME": "analytics@127.0.0.1",
                        "ERLANG_DISTRIBUTION": "none"
                    }
                },
                
                # API Keys from External Secrets
                "secret": {
                    "jwt": {
                        "existingSecret": "supabase-jwt",
                        "secretKeys": {
                            "jwt": "jwt-secret"
                        }
                    },
                    "apiKeys": {
                        "existingSecret": "supabase-api-keys",
                        "secretKeys": {
                            "anon": "anon-key",
                            "serviceRole": "service-role-key"
                        }
                    }
                }
            })],
            depends_on=self._get_supabase_dependencies()
        )
    
    def configure_horizontal_pod_autoscalers(self):
        """Configure HPA for key Supabase components"""
        # HPA for Kong API Gateway (most critical component for scaling)
        # HPA temporarily disabled due to CDKTF Kubernetes provider compatibility issues
        # The 'metrics' field structure causes serialization errors in current CDKTF version
        # Multiple replicas are configured directly in deployment spec instead
        print("HPA configuration temporarily disabled - using static replica scaling")
    
    def setup_ingress(self):
        """Set up ALB Ingress for secure external access"""
        # Create ALB Ingress for Supabase services
        self.supabase_ingress = IngressV1(
            self, "supabase_ingress",
            metadata={
                "name": "supabase-ingress",
                "namespace": "supabase",
                "annotations": {
                    "kubernetes.io/ingress.class": "alb",
                    "alb.ingress.kubernetes.io/scheme": "internet-facing",
                    "alb.ingress.kubernetes.io/target-type": "ip",
                    "alb.ingress.kubernetes.io/group.name": "supabase",
                    "alb.ingress.kubernetes.io/listen-ports": '[{"HTTP": 80}, {"HTTPS": 443}]',
                    "alb.ingress.kubernetes.io/ssl-redirect": "443",
                    "alb.ingress.kubernetes.io/certificate-arn": "arn:aws:acm:us-east-1:ACCOUNT_ID:certificate/CERT_ID",  # User needs to provide
                    "alb.ingress.kubernetes.io/healthcheck-path": "/health",
                    "alb.ingress.kubernetes.io/healthcheck-interval-seconds": "30",
                    "alb.ingress.kubernetes.io/healthcheck-timeout-seconds": "5",
                    "alb.ingress.kubernetes.io/healthy-threshold-count": "2",
                    "alb.ingress.kubernetes.io/unhealthy-threshold-count": "3",
                    "alb.ingress.kubernetes.io/load-balancer-attributes": "idle_timeout.timeout_seconds=60",
                    "alb.ingress.kubernetes.io/wafv2-acl-arn": "arn:aws:wafv2:us-east-1:ACCOUNT_ID:regional/webacl/NAME/ID"  # Optional WAF
                }
            },
            spec={
                "ingress_class_name": "alb",
                "rule": [
                    {
                        "http": {
                            "path": [
                                {
                                    "path": "/",
                                    "path_type": "Prefix",
                                    "backend": {
                                        "service": {
                                            "name": "supabase-kong",
                                            "port": {
                                                "number": 8000
                                            }
                                        }
                                    }
                                },
                                {
                                    "path": "/dashboard",
                                    "path_type": "Prefix",
                                    "backend": {
                                        "service": {
                                            "name": "supabase-studio",
                                            "port": {
                                                "number": 3000
                                            }
                                        }
                                    }
                                }
                            ]
                        }
                    }
                ]
            },
            depends_on=[self.supabase_helm, self.aws_lb_controller]
        )
        
        # Create network policies for security
        self.network_policy = Manifest(
            self, "network_policy",
            manifest={
                "apiVersion": "networking.k8s.io/v1",
                "kind": "NetworkPolicy",
                "metadata": {
                    "name": "supabase-network-policy",
                    "namespace": "supabase"
                },
                "spec": {
                    "podSelector": {
                        "matchLabels": {
                            "app": "supabase"
                        }
                    },
                    "policyTypes": ["Ingress", "Egress"],
                    "ingress": [
                        {
                            "from": [
                                {
                                    "namespaceSelector": {
                                        "matchLabels": {
                                            "name": "supabase"
                                        }
                                    }
                                },
                                {
                                    "namespaceSelector": {
                                        "matchLabels": {
                                            "name": "aws-load-balancer-controller"
                                        }
                                    }
                                }
                            ],
                            "ports": [
                                {"protocol": "TCP", "port": 8000},
                                {"protocol": "TCP", "port": 3000},
                                {"protocol": "TCP", "port": 5432}
                            ]
                        }
                    ],
                    "egress": [
                        {
                            "to": [],
                            "ports": [
                                {"protocol": "TCP", "port": 443},
                                {"protocol": "TCP", "port": 80},
                                {"protocol": "TCP", "port": 5432},
                                {"protocol": "UDP", "port": 53}
                            ]
                        }
                    ]
                }
            },
            depends_on=[self.supabase_helm]
        )
    
    def _get_supabase_dependencies(self):
        """Get conditional dependencies for Supabase Helm deployment"""
        dependencies = [self.supabase_storage_class]
        
        # Only add External Secrets dependencies if they were created
        if self.enable_external_secrets:
            dependencies.extend([
                self.external_secret_db,
                self.external_secret_jwt,
                self.external_secret_api_keys
            ])
        
        return dependencies