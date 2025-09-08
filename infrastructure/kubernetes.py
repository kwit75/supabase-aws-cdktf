from constructs import Construct
from cdktf_cdktf_provider_helm.release import Release
from cdktf_cdktf_provider_kubernetes.manifest import Manifest
from cdktf_cdktf_provider_kubernetes.namespace import Namespace


class KubernetesConstruct(Construct):
    def __init__(self, scope: Construct, id: str, 
                 cluster_name: str,
                 external_secrets_role_arn: str, 
                 cluster_autoscaler_role_arn: str):
        super().__init__(scope, id)
        
        self.cluster_name = cluster_name
        self.external_secrets_role_arn = external_secrets_role_arn
        self.cluster_autoscaler_role_arn = cluster_autoscaler_role_arn
        
        self.install_metrics_server()
    
    def create_namespaces(self):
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
        
        # External Secrets System namespace will be created by the Helm chart
    
    def install_external_secrets_operator(self):
        # External Secrets Operator Helm release
        self.external_secrets_release = Release(
            self, "external_secrets_release",
            name="external-secrets",
            repository="https://charts.external-secrets.io",
            chart="external-secrets",
            version="0.9.11",
            namespace="external-secrets-system",
            create_namespace=True,
            
            values=[
                """
installCRDs: true
webhook:
  port: 9443
certController:
  enable: true
resources:
  requests:
    cpu: 100m
    memory: 128Mi
  limits:
    cpu: 200m
    memory: 256Mi
"""
            ],
            
            timeout=600,  # 10 minutes timeout
            wait=True
        )
    
    
    def install_cluster_autoscaler(self):
        # Cluster Autoscaler Helm release
        self.cluster_autoscaler_release = Release(
            self, "cluster_autoscaler_release",
            name="cluster-autoscaler",
            repository="https://kubernetes.github.io/autoscaler",
            chart="cluster-autoscaler",
            version="9.29.0",
            namespace="kube-system",
            
            values=[
                f"""
autoDiscovery:
  clusterName: {self.cluster_name}
  
awsRegion: us-east-1

resources:
  requests:
    cpu: 100m
    memory: 300Mi
  limits:
    cpu: 100m
    memory: 600Mi

serviceAccount:
  create: true
  name: cluster-autoscaler
  annotations:
    eks.amazonaws.com/role-arn: {self.cluster_autoscaler_role_arn}

rbac:
  create: true
  serviceAccount:
    create: true
    name: cluster-autoscaler

nodeSelector:
  kubernetes.io/os: linux

extraArgs:
  logtostderr: true
  stderrthreshold: info
  v: 4
  skip-nodes-with-local-storage: false
  expander: least-waste
  node-group-auto-discovery: "asg:tag=k8s.io/cluster-autoscaler/enabled,k8s.io/cluster-autoscaler/{self.cluster_name}"
  balance-similar-node-groups: true
  skip-nodes-with-system-pods: false
  scale-down-enabled: true
  scale-down-delay-after-add: 2m
  scale-down-unneeded-time: 1m
  scale-down-util-threshold: 0.5
  max-node-provision-time: 15m
"""
            ],
            
            timeout=600,
            wait=True,
            depends_on=[self.external_secrets_release]
        )
    
    def install_metrics_server(self):
        # Metrics Server Helm release for HPA support
        self.metrics_server_release = Release(
            self, "metrics_server_release",
            name="metrics-server",
            repository="https://kubernetes-sigs.github.io/metrics-server/",
            chart="metrics-server",
            version="3.12.1",
            namespace="kube-system",
            
            values=[
                """
args:
  - --kubelet-insecure-tls
  - --kubelet-preferred-address-types=InternalIP,ExternalIP,Hostname
  - --kubelet-use-node-status-port
  - --metric-resolution=15s

resources:
  requests:
    cpu: 100m
    memory: 200Mi
  limits:
    cpu: 100m
    memory: 200Mi

replicas: 1

nodeSelector:
  kubernetes.io/os: linux
"""
            ],
            
            timeout=300,
            wait=True
        )