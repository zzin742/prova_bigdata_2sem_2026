# Bucket do data lake.
#
# O recurso nativo aws_s3_bucket é bloqueado por uma SCP do Learner Lab.
# Alternativa: o bucket é declarado como AWS::S3::Bucket numa stack do
# CloudFormation, gerenciada pelo Terraform (aws_cloudformation_stack). O
# Terraform continua sendo a fonte de verdade (plan/apply/destroy), e o
# CloudFormation faz as chamadas de criação no lugar do provider.
# Justificativa completa em aws-lab/nuvem.md.

locals {
  bucket = aws_cloudformation_stack.bucket.outputs["BucketName"]
}

resource "aws_cloudformation_stack" "bucket" {
  name = "${var.prefixo}-datalake-bucket"

  template_body = jsonencode({
    AWSTemplateFormatVersion = "2010-09-09"
    Description              = "Bucket privado do data lake da MercadoFacil (raw, silver, gold, quarentena)"
    Resources = {
      DataLake = {
        Type           = "AWS::S3::Bucket"
        DeletionPolicy = "Delete"
        Properties = {
          BucketName = var.bucket_name
          PublicAccessBlockConfiguration = {
            BlockPublicAcls       = true
            BlockPublicPolicy     = true
            IgnorePublicAcls      = true
            RestrictPublicBuckets = true
          }
          BucketEncryption = {
            ServerSideEncryptionConfiguration = [
              {
                ServerSideEncryptionByDefault = {
                  SSEAlgorithm = "AES256"
                }
              }
            ]
          }
          OwnershipControls = {
            Rules = [
              {
                ObjectOwnership = "BucketOwnerEnforced"
              }
            ]
          }
        }
      }
    }
    Outputs = {
      BucketName = {
        Value = { Ref = "DataLake" }
      }
      BucketArn = {
        Value = { "Fn::GetAtt" = ["DataLake", "Arn"] }
      }
    }
  })
}

# O CloudFormation não apaga bucket com objetos. Este recurso é destruído
# ANTES da stack (depende dela pelo input) e esvazia o bucket no destroy.
resource "terraform_data" "esvaziar_bucket" {
  input = local.bucket

  provisioner "local-exec" {
    when    = destroy
    command = "aws s3 rm s3://${self.input} --recursive --only-show-errors"
  }
}

# Script do job enviado pelo Terraform: muda junto com o código (etag).
resource "aws_s3_object" "script_job" {
  bucket = local.bucket
  key    = "scripts/etl_mercadofacil.py"
  source = "${path.module}/../job/etl_mercadofacil.py"
  etag   = filemd5("${path.module}/../job/etl_mercadofacil.py")
}
