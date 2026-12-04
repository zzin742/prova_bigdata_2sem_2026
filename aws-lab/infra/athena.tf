resource "aws_athena_workgroup" "mercadofacil" {
  name          = "${var.prefixo}-wg"
  description   = "Consultas sobre a gold e comparação raw x silver"
  force_destroy = true

  configuration {
    enforce_workgroup_configuration    = true
    publish_cloudwatch_metrics_enabled = true

    result_configuration {
      output_location = "s3://${local.bucket}/athena-results/"
    }
  }
}
