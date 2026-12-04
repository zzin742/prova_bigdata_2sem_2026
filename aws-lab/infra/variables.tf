variable "aws_region" {
  description = "Região da AWS. O Learner Lab só permite us-east-1."
  type        = string
  default     = "us-east-1"

  validation {
    condition     = var.aws_region == "us-east-1"
    error_message = "O AWS Academy Learner Lab só opera em us-east-1."
  }
}

variable "lab_role_arn" {
  description = "ARN da LabRole da conta do aluno (arn:aws:iam::<conta>:role/LabRole). Não criamos roles."
  type        = string

  validation {
    condition     = can(regex("^arn:aws:iam::[0-9]{12}:role/LabRole$", var.lab_role_arn))
    error_message = "Informe o ARN da LabRole no formato arn:aws:iam::<12 dígitos>:role/LabRole."
  }
}

variable "bucket_name" {
  description = "Nome globalmente único do bucket do data lake (ex.: mercadofacil-<ra>-<sufixo>)."
  type        = string

  validation {
    condition     = can(regex("^[a-z0-9][a-z0-9.-]{1,61}[a-z0-9]$", var.bucket_name))
    error_message = "Nome de bucket S3 inválido (3 a 63 caracteres, minúsculas, dígitos, ponto e hífen)."
  }
}

variable "prefixo" {
  description = "Prefixo dos nomes dos recursos do Glue e do Athena."
  type        = string
  default     = "mercadofacil"
}

variable "glue_database" {
  description = "Nome do banco no Glue Data Catalog."
  type        = string
  default     = "mercadofacil"
}

variable "glue_worker_type" {
  description = "Tipo de worker do Glue Job (G.1X = 4 vCPU, 16 GB, 1 DPU)."
  type        = string
  default     = "G.1X"
}

variable "glue_number_of_workers" {
  description = "Número de workers do Glue Job (mínimo 2 para G.1X)."
  type        = number
  default     = 2

  validation {
    condition     = var.glue_number_of_workers >= 2
    error_message = "O Glue exige ao menos 2 workers para G.1X."
  }
}
