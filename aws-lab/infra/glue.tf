resource "aws_glue_catalog_database" "mercadofacil" {
  name        = var.glue_database
  description = "Catálogo do data lake da MercadoFacil (tabelas gold via crawler; raw e silver para a comparação no Athena)"
}

resource "aws_glue_job" "etl" {
  name              = "${var.prefixo}-etl"
  description       = "raw (JSONL) -> silver (Parquet validado + quarentena) -> gold (tabelas de negócio)"
  role_arn          = var.lab_role_arn
  glue_version      = "4.0"
  worker_type       = var.glue_worker_type
  number_of_workers = var.glue_number_of_workers
  timeout           = 30
  max_retries       = 0

  command {
    name            = "glueetl"
    python_version  = "3"
    script_location = "s3://${local.bucket}/${aws_s3_object.script_job.key}"
  }

  default_arguments = {
    "--job-language"                     = "python"
    "--RAW_PATH"                         = "s3://${local.bucket}/raw/"
    "--SILVER_PATH"                      = "s3://${local.bucket}/silver/"
    "--GOLD_PATH"                        = "s3://${local.bucket}/gold/"
    "--QUARENTENA_PATH"                  = "s3://${local.bucket}/quarentena/"
    "--TempDir"                          = "s3://${local.bucket}/glue-temp/"
    "--enable-metrics"                   = "true"
    "--enable-continuous-cloudwatch-log" = "true"
    "--enable-job-insights"              = "true"
  }

  execution_property {
    max_concurrent_runs = 1
  }
}

resource "aws_glue_crawler" "gold" {
  name          = "${var.prefixo}-crawler-gold"
  description   = "Cataloga as tabelas da camada gold"
  role          = var.lab_role_arn
  database_name = aws_glue_catalog_database.mercadofacil.name
  table_prefix  = "gold_"

  s3_target {
    path = "s3://${local.bucket}/gold/"
  }

  schema_change_policy {
    delete_behavior = "DELETE_FROM_DATABASE"
    update_behavior = "UPDATE_IN_DATABASE"
  }

  # Nível 3 = s3://bucket/gold/<tabela>/ : uma tabela por pasta, mesmo que
  # duas gold tenham schemas parecidos.
  configuration = jsonencode({
    Version = 1.0
    Grouping = {
      TableLevelConfiguration = 3
    }
  })
}

# ---------------------------------------------------------------------------
# Mesma tabela (eventos) em duas organizações físicas, para a comparação no
# Athena (aws-lab/nuvem.md, seção 3):
#   raw_events    -> JSON Lines, sem partição (como chegou)
#   silver_events -> Parquet + Snappy, particionado por event_type
# ---------------------------------------------------------------------------
resource "aws_glue_catalog_table" "raw_events" {
  name          = "raw_events"
  database_name = aws_glue_catalog_database.mercadofacil.name
  table_type    = "EXTERNAL_TABLE"

  parameters = {
    classification = "json"
  }

  storage_descriptor {
    location      = "s3://${local.bucket}/raw/events/"
    input_format  = "org.apache.hadoop.mapred.TextInputFormat"
    output_format = "org.apache.hadoop.hive.ql.io.HiveIgnoreKeyTextOutputFormat"

    ser_de_info {
      serialization_library = "org.openx.data.jsonserde.JsonSerDe"
    }

    columns {
      name = "event_id"
      type = "string"
    }
    columns {
      name = "user_id"
      type = "bigint"
    }
    columns {
      name = "product_id"
      type = "bigint"
    }
    columns {
      name = "event_type"
      type = "string"
    }
    columns {
      name = "price"
      type = "double"
    }
    columns {
      name = "ts"
      type = "bigint"
    }
  }
}

resource "aws_glue_catalog_table" "silver_events" {
  name          = "silver_events"
  database_name = aws_glue_catalog_database.mercadofacil.name
  table_type    = "EXTERNAL_TABLE"

  # Partition projection: o Athena calcula as partições a partir do
  # domínio fechado de event_type, sem MSCK REPAIR nem crawler.
  parameters = {
    classification                 = "parquet"
    "parquet.compression"          = "SNAPPY"
    "projection.enabled"           = "true"
    "projection.event_type.type"   = "enum"
    "projection.event_type.values" = "view,add_to_cart,purchase"
    "storage.location.template"    = "s3://${local.bucket}/silver/events/event_type=$${event_type}/"
  }

  partition_keys {
    name = "event_type"
    type = "string"
  }

  storage_descriptor {
    location      = "s3://${local.bucket}/silver/events/"
    input_format  = "org.apache.hadoop.hive.ql.io.parquet.MapredParquetInputFormat"
    output_format = "org.apache.hadoop.hive.ql.io.parquet.MapredParquetOutputFormat"

    ser_de_info {
      serialization_library = "org.apache.hadoop.hive.ql.io.parquet.serde.ParquetHiveSerDe"
    }

    columns {
      name = "event_id"
      type = "string"
    }
    columns {
      name = "user_id"
      type = "bigint"
    }
    columns {
      name = "product_id"
      type = "bigint"
    }
    columns {
      name = "price"
      type = "decimal(12,2)"
    }
    columns {
      name = "ts"
      type = "bigint"
    }
    columns {
      name = "event_date"
      type = "date"
    }
  }
}
