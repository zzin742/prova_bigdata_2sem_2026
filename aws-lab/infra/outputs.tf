output "bucket_name" {
  description = "Bucket do data lake"
  value       = local.bucket
}

output "bucket_arn" {
  description = "ARN do bucket do data lake"
  value       = aws_cloudformation_stack.bucket.outputs["BucketArn"]
}

output "raw_uri" {
  description = "Prefixo da camada raw (destino do upload do dataset em escala)"
  value       = "s3://${local.bucket}/raw/"
}

output "glue_job_name" {
  description = "Nome do Glue Job"
  value       = aws_glue_job.etl.name
}

output "glue_crawler_name" {
  description = "Nome do crawler da gold"
  value       = aws_glue_crawler.gold.name
}

output "glue_database_name" {
  description = "Banco do Glue Data Catalog"
  value       = aws_glue_catalog_database.mercadofacil.name
}

output "athena_workgroup" {
  description = "Workgroup do Athena (resultados em athena-results/)"
  value       = aws_athena_workgroup.mercadofacil.name
}
