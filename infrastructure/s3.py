from constructs import Construct
from cdktf_cdktf_provider_aws.s3_bucket import S3Bucket
from cdktf_cdktf_provider_aws.s3_bucket_versioning import S3BucketVersioningA
from cdktf_cdktf_provider_aws.s3_bucket_server_side_encryption_configuration import S3BucketServerSideEncryptionConfigurationA
from cdktf_cdktf_provider_aws.s3_bucket_public_access_block import S3BucketPublicAccessBlock
from cdktf_cdktf_provider_aws.s3_bucket_cors_configuration import S3BucketCorsConfiguration
from cdktf_cdktf_provider_random.string_resource import StringResource


class S3Construct(Construct):
    def __init__(self, scope: Construct, id: str):
        super().__init__(scope, id)
        
        # Generate a random suffix for the bucket name to ensure uniqueness
        bucket_suffix = StringResource(
            self, "bucket_suffix",
            length=8,
            special=False,
            upper=False
        )
        
        # S3 bucket for Supabase storage
        self.bucket = S3Bucket(
            self, "storage_bucket",
            bucket=f"supabase-storage-${{{bucket_suffix.result}}}",
            tags={
                "Name": "supabase-storage-bucket",
                "Purpose": "Supabase file storage"
            }
        )
        
        # Enable versioning
        S3BucketVersioningA(
            self, "storage_bucket_versioning",
            bucket=self.bucket.id,
            versioning_configuration={
                "status": "Enabled"
            }
        )
        
        # Configure server-side encryption
        S3BucketServerSideEncryptionConfigurationA(
            self, "storage_bucket_encryption",
            bucket=self.bucket.id,
            rule=[{
                "apply_server_side_encryption_by_default": {
                    "sse_algorithm": "AES256"
                },
                "bucket_key_enabled": True
            }]
        )
        
        # Block public access
        S3BucketPublicAccessBlock(
            self, "storage_bucket_pab",
            bucket=self.bucket.id,
            block_public_acls=True,
            block_public_policy=True,
            ignore_public_acls=True,
            restrict_public_buckets=True
        )
        
        # Configure CORS for web access
        S3BucketCorsConfiguration(
            self, "storage_bucket_cors",
            bucket=self.bucket.id,
            cors_rule=[{
                "allowedHeaders": ["*"],
                "allowedMethods": ["GET", "POST", "PUT", "DELETE", "HEAD"],
                "allowedOrigins": ["*"],  # Should be restricted to your domain in production
                "exposeHeaders": ["ETag", "x-amz-request-id"],
                "maxAgeSeconds": 3000
            }]
        )
        
        self.bucket_name = self.bucket.bucket
        self.bucket_arn = self.bucket.arn
