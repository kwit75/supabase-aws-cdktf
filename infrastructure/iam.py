from constructs import Construct
from cdktf_cdktf_provider_aws.iam_role import IamRole
from cdktf_cdktf_provider_aws.iam_role_policy_attachment import IamRolePolicyAttachment
from cdktf_cdktf_provider_aws.iam_policy import IamPolicy
from cdktf_cdktf_provider_aws.iam_instance_profile import IamInstanceProfile
from cdktf_cdktf_provider_aws.data_aws_caller_identity import DataAwsCallerIdentity
import json


class IamConstruct(Construct):
    def __init__(self, scope: Construct, id: str):
        super().__init__(scope, id)
        
        # Get current AWS account ID
        self.current_account = DataAwsCallerIdentity(self, "current")
        
        self.create_eks_cluster_role()
        self.create_eks_node_group_role()
    
    def create_oidc_roles(self, oidc_provider_arn: str, oidc_provider_url: str):
        self.oidc_provider_arn = oidc_provider_arn
        self.oidc_provider_url = oidc_provider_url
        self.create_external_secrets_role()
        self.create_aws_load_balancer_controller_role()
        self.create_cluster_autoscaler_role()
    
    def create_eks_cluster_role(self):
        # EKS Cluster Service Role
        self.eks_cluster_role = IamRole(
            self, "eks_cluster_role",
            name="supabase-eks-cluster-role",
            assume_role_policy=json.dumps({
                "Version": "2012-10-17",
                "Statement": [
                    {
                        "Effect": "Allow",
                        "Principal": {
                            "Service": "eks.amazonaws.com"
                        },
                        "Action": "sts:AssumeRole"
                    }
                ]
            }),
            tags={
                "Name": "supabase-eks-cluster-role"
            }
        )
        
        # Attach required policies
        IamRolePolicyAttachment(
            self, "eks_cluster_policy",
            role=self.eks_cluster_role.name,
            policy_arn="arn:aws:iam::aws:policy/AmazonEKSClusterPolicy"
        )
        
        self.eks_cluster_role_arn = self.eks_cluster_role.arn
    
    def create_eks_node_group_role(self):
        # EKS Node Group Role
        self.eks_node_group_role = IamRole(
            self, "eks_node_group_role",
            name="supabase-eks-node-group-role",
            assume_role_policy=json.dumps({
                "Version": "2012-10-17",
                "Statement": [
                    {
                        "Effect": "Allow",
                        "Principal": {
                            "Service": "ec2.amazonaws.com"
                        },
                        "Action": "sts:AssumeRole"
                    }
                ]
            }),
            tags={
                "Name": "supabase-eks-node-group-role"
            }
        )
        
        # Attach required policies
        policies = [
            "arn:aws:iam::aws:policy/AmazonEKSWorkerNodePolicy",
            "arn:aws:iam::aws:policy/AmazonEKS_CNI_Policy",
            "arn:aws:iam::aws:policy/AmazonEC2ContainerRegistryReadOnly"
        ]
        
        for i, policy_arn in enumerate(policies):
            IamRolePolicyAttachment(
                self, f"eks_node_group_policy_{i}",
                role=self.eks_node_group_role.name,
                policy_arn=policy_arn
            )
        
        # Additional policy for S3 access
        s3_policy = IamPolicy(
            self, "eks_node_s3_policy",
            name="supabase-eks-node-s3-policy",
            description="S3 access policy for Supabase storage",
            policy=json.dumps({
                "Version": "2012-10-17",
                "Statement": [
                    {
                        "Effect": "Allow",
                        "Action": [
                            "s3:GetObject",
                            "s3:PutObject",
                            "s3:DeleteObject",
                            "s3:ListBucket"
                        ],
                        "Resource": [
                            "arn:aws:s3:::supabase-storage-*",
                            "arn:aws:s3:::supabase-storage-*/*"
                        ]
                    }
                ]
            })
        )
        
        IamRolePolicyAttachment(
            self, "eks_node_s3_policy_attachment",
            role=self.eks_node_group_role.name,
            policy_arn=s3_policy.arn
        )
        
        self.eks_node_group_role_arn = self.eks_node_group_role.arn
    
    
    def create_external_secrets_role(self):
        # External Secrets Operator IAM Role
        self.external_secrets_role = IamRole(
            self, "external_secrets_role",
            name="supabase-external-secrets-role",
            assume_role_policy=json.dumps({
                "Version": "2012-10-17",
                "Statement": [
                    {
                        "Effect": "Allow",
                        "Principal": {
                            "Federated": self.oidc_provider_arn
                        },
                        "Action": "sts:AssumeRoleWithWebIdentity",
                        "Condition": {
                            "StringEquals": {
                                f"{self.oidc_provider_url.replace('https://', '')}:aud": "sts.amazonaws.com",
                                f"{self.oidc_provider_url.replace('https://', '')}:sub": [
                                    "system:serviceaccount:external-secrets-system:external-secrets",
                                    "system:serviceaccount:supabase:external-secrets-sa"
                                ]
                            }
                        }
                    }
                ]
            }),
            tags={
                "Name": "supabase-external-secrets-role"
            }
        )
        
        # External Secrets Policy
        external_secrets_policy = IamPolicy(
            self, "external_secrets_policy",
            name="supabase-external-secrets-policy",
            description="IAM policy for External Secrets Operator",
            policy=json.dumps({
                "Version": "2012-10-17",
                "Statement": [
                    {
                        "Effect": "Allow",
                        "Action": [
                            "secretsmanager:DescribeSecret",
                            "secretsmanager:GetSecretValue"
                        ],
                        "Resource": "arn:aws:secretsmanager:*:*:secret:supabase/*"
                    }
                ]
            })
        )
        
        IamRolePolicyAttachment(
            self, "external_secrets_policy_attachment",
            role=self.external_secrets_role.name,
            policy_arn=external_secrets_policy.arn
        )
    
    def create_aws_load_balancer_controller_role(self):
        # AWS Load Balancer Controller IAM Role
        self.aws_lb_controller_role = IamRole(
            self, "aws_lb_controller_role",
            name="supabase-aws-lb-controller-role",
            assume_role_policy=json.dumps({
                "Version": "2012-10-17",
                "Statement": [
                    {
                        "Effect": "Allow",
                        "Principal": {
                            "Federated": self.oidc_provider_arn
                        },
                        "Action": "sts:AssumeRoleWithWebIdentity",
                        "Condition": {
                            "StringEquals": {
                                f"{self.oidc_provider_url}:sub": "system:serviceaccount:aws-load-balancer-controller:aws-load-balancer-controller",
                                f"{self.oidc_provider_url}:aud": "sts.amazonaws.com"
                            }
                        }
                    }
                ]
            }),
            tags={
                "Name": "supabase-aws-lb-controller-role"
            }
        )
        
        # AWS Load Balancer Controller Policy
        aws_lb_controller_policy = IamPolicy(
            self, "aws_lb_controller_policy",
            name="supabase-aws-lb-controller-policy",
            description="IAM policy for AWS Load Balancer Controller",
            policy=json.dumps({
                "Version": "2012-10-17",
                "Statement": [
                    {
                        "Effect": "Allow",
                        "Action": [
                            "iam:CreateServiceLinkedRole",
                            "ec2:DescribeAccountAttributes",
                            "ec2:DescribeAddresses",
                            "ec2:DescribeAvailabilityZones",
                            "ec2:DescribeInternetGateways",
                            "ec2:DescribeVpcs",
                            "ec2:DescribeSubnets",
                            "ec2:DescribeSecurityGroups",
                            "ec2:DescribeInstances",
                            "ec2:DescribeNetworkInterfaces",
                            "ec2:DescribeTags",
                            "ec2:GetCoipPoolUsage",
                            "ec2:DescribeCoipPools",
                            "elasticloadbalancing:DescribeLoadBalancers",
                            "elasticloadbalancing:DescribeLoadBalancerAttributes",
                            "elasticloadbalancing:DescribeListeners",
                            "elasticloadbalancing:DescribeListenerCertificates",
                            "elasticloadbalancing:DescribeSSLPolicies",
                            "elasticloadbalancing:DescribeRules",
                            "elasticloadbalancing:DescribeTargetGroups",
                            "elasticloadbalancing:DescribeTargetGroupAttributes",
                            "elasticloadbalancing:DescribeTargetHealth",
                            "elasticloadbalancing:DescribeTags"
                        ],
                        "Resource": "*"
                    },
                    {
                        "Effect": "Allow",
                        "Action": [
                            "cognito-idp:DescribeUserPoolClient",
                            "acm:ListCertificates",
                            "acm:DescribeCertificate",
                            "iam:ListServerCertificates",
                            "iam:GetServerCertificate",
                            "waf-regional:GetWebACL",
                            "waf-regional:GetWebACLForResource",
                            "waf-regional:AssociateWebACL",
                            "waf-regional:DisassociateWebACL",
                            "wafv2:GetWebACL",
                            "wafv2:GetWebACLForResource",
                            "wafv2:AssociateWebACL",
                            "wafv2:DisassociateWebACL",
                            "shield:DescribeProtection",
                            "shield:GetSubscriptionState",
                            "shield:DescribeSubscription",
                            "shield:CreateProtection",
                            "shield:DeleteProtection"
                        ],
                        "Resource": "*"
                    },
                    {
                        "Effect": "Allow",
                        "Action": [
                            "ec2:AuthorizeSecurityGroupIngress",
                            "ec2:RevokeSecurityGroupIngress"
                        ],
                        "Resource": "*"
                    },
                    {
                        "Effect": "Allow",
                        "Action": [
                            "ec2:CreateSecurityGroup"
                        ],
                        "Resource": "*"
                    },
                    {
                        "Effect": "Allow",
                        "Action": [
                            "ec2:CreateTags"
                        ],
                        "Resource": "arn:aws:ec2:*:*:security-group/*",
                        "Condition": {
                            "StringEquals": {
                                "ec2:CreateAction": "CreateSecurityGroup"
                            },
                            "Null": {
                                "aws:RequestTag/elbv2.k8s.aws/cluster": "false"
                            }
                        }
                    },
                    {
                        "Effect": "Allow",
                        "Action": [
                            "elasticloadbalancing:CreateLoadBalancer",
                            "elasticloadbalancing:CreateTargetGroup"
                        ],
                        "Resource": "*",
                        "Condition": {
                            "Null": {
                                "aws:RequestTag/elbv2.k8s.aws/cluster": "false"
                            }
                        }
                    },
                    {
                        "Effect": "Allow",
                        "Action": [
                            "elasticloadbalancing:CreateListener",
                            "elasticloadbalancing:DeleteListener",
                            "elasticloadbalancing:CreateRule",
                            "elasticloadbalancing:DeleteRule"
                        ],
                        "Resource": "*"
                    },
                    {
                        "Effect": "Allow",
                        "Action": [
                            "elasticloadbalancing:AddTags",
                            "elasticloadbalancing:RemoveTags"
                        ],
                        "Resource": [
                            "arn:aws:elasticloadbalancing:*:*:targetgroup/*/*",
                            "arn:aws:elasticloadbalancing:*:*:loadbalancer/net/*/*",
                            "arn:aws:elasticloadbalancing:*:*:loadbalancer/app/*/*"
                        ],
                        "Condition": {
                            "Null": {
                                "aws:RequestTag/elbv2.k8s.aws/cluster": "true",
                                "aws:ResourceTag/elbv2.k8s.aws/cluster": "false"
                            }
                        }
                    },
                    {
                        "Effect": "Allow",
                        "Action": [
                            "elasticloadbalancing:AddTags",
                            "elasticloadbalancing:RemoveTags"
                        ],
                        "Resource": [
                            "arn:aws:elasticloadbalancing:*:*:listener/net/*/*/*",
                            "arn:aws:elasticloadbalancing:*:*:listener/app/*/*/*",
                            "arn:aws:elasticloadbalancing:*:*:listener-rule/net/*/*/*",
                            "arn:aws:elasticloadbalancing:*:*:listener-rule/app/*/*/*"
                        ]
                    },
                    {
                        "Effect": "Allow",
                        "Action": [
                            "elasticloadbalancing:ModifyLoadBalancerAttributes",
                            "elasticloadbalancing:SetIpAddressType",
                            "elasticloadbalancing:SetSecurityGroups",
                            "elasticloadbalancing:SetSubnets",
                            "elasticloadbalancing:DeleteLoadBalancer",
                            "elasticloadbalancing:ModifyTargetGroup",
                            "elasticloadbalancing:ModifyTargetGroupAttributes",
                            "elasticloadbalancing:DeleteTargetGroup"
                        ],
                        "Resource": "*",
                        "Condition": {
                            "Null": {
                                "aws:ResourceTag/elbv2.k8s.aws/cluster": "false"
                            }
                        }
                    },
                    {
                        "Effect": "Allow",
                        "Action": [
                            "elasticloadbalancing:RegisterTargets",
                            "elasticloadbalancing:DeregisterTargets"
                        ],
                        "Resource": "arn:aws:elasticloadbalancing:*:*:targetgroup/*/*"
                    },
                    {
                        "Effect": "Allow",
                        "Action": [
                            "elasticloadbalancing:SetWebAcl",
                            "elasticloadbalancing:ModifyListener",
                            "elasticloadbalancing:AddListenerCertificates",
                            "elasticloadbalancing:RemoveListenerCertificates",
                            "elasticloadbalancing:ModifyRule"
                        ],
                        "Resource": "*"
                    }
                ]
            })
        )
        
        IamRolePolicyAttachment(
            self, "aws_lb_controller_policy_attachment",
            role=self.aws_lb_controller_role.name,
            policy_arn=aws_lb_controller_policy.arn
        )
    
    def create_cluster_autoscaler_role(self):
        # Cluster Autoscaler IAM Role
        self.cluster_autoscaler_role = IamRole(
            self, "cluster_autoscaler_role",
            name="supabase-cluster-autoscaler-role",
            assume_role_policy=json.dumps({
                "Version": "2012-10-17",
                "Statement": [
                    {
                        "Effect": "Allow",
                        "Principal": {
                            "Federated": self.oidc_provider_arn
                        },
                        "Action": "sts:AssumeRoleWithWebIdentity",
                        "Condition": {
                            "StringEquals": {
                                f"{self.oidc_provider_url}:sub": "system:serviceaccount:kube-system:cluster-autoscaler",
                                f"{self.oidc_provider_url}:aud": "sts.amazonaws.com"
                            }
                        }
                    }
                ]
            }),
            tags={
                "Name": "supabase-cluster-autoscaler-role"
            }
        )
        
        # Cluster Autoscaler Policy
        cluster_autoscaler_policy = IamPolicy(
            self, "cluster_autoscaler_policy",
            name="supabase-cluster-autoscaler-policy",
            description="IAM policy for Cluster Autoscaler",
            policy=json.dumps({
                "Version": "2012-10-17",
                "Statement": [
                    {
                        "Effect": "Allow",
                        "Action": [
                            "autoscaling:DescribeAutoScalingGroups",
                            "autoscaling:DescribeAutoScalingInstances",
                            "autoscaling:DescribeLaunchConfigurations",
                            "autoscaling:DescribeTags",
                            "autoscaling:SetDesiredCapacity",
                            "autoscaling:TerminateInstanceInAutoScalingGroup",
                            "ec2:DescribeLaunchTemplateVersions"
                        ],
                        "Resource": "*"
                    }
                ]
            })
        )
        
        IamRolePolicyAttachment(
            self, "cluster_autoscaler_policy_attachment",
            role=self.cluster_autoscaler_role.name,
            policy_arn=cluster_autoscaler_policy.arn
        )
