variable "aws_region" {
  description = "AWS region for the bucket and the weekly job. CloudFront itself is global."
  type        = string
  default     = "us-east-1"
}

variable "project_name" {
  description = "Short name used on AWS resources."
  type        = string
  default     = "confluence-dr"
}

variable "bucket_name" {
  description = "Globally unique S3 bucket name, for example furqan-confluence-dr-test."
  type        = string
  validation {
    condition     = can(regex("^[a-z0-9][a-z0-9.-]{1,61}[a-z0-9]$", var.bucket_name))
    error_message = "Use a lowercase bucket name, 3-63 characters, with letters, numbers, dots, and hyphens."
  }
}

variable "basic_auth_username" {
  description = "Shared username the browser will ask for."
  type        = string
  default     = "team"
  validation {
    condition     = length(var.basic_auth_username) > 0 && !strcontains(var.basic_auth_username, ":")
    error_message = "The username cannot be empty or contain a colon."
  }
}

variable "basic_auth_password" {
  description = "Shared password. Stored in Terraform state and in the CloudFront function."
  type        = string
  sensitive   = true
  validation {
    condition     = length(var.basic_auth_password) >= 12 && !strcontains(var.basic_auth_password, ":")
    error_message = "Use a password of at least 12 characters, with no colon."
  }
}

variable "retention_copies" {
  description = "How many dated copies to keep in S3. The default keeps this week and the previous one."
  type        = number
  default     = 2
  validation {
    condition     = var.retention_copies >= 1 && var.retention_copies <= 8
    error_message = "Keep between 1 and 8 copies."
  }
}

variable "enable_weekly_job" {
  description = "Create the weekly Step Functions job. Leave false until the laptop export works."
  type        = bool
  default     = false
}

variable "schedule_expression" {
  description = "EventBridge schedule in UTC. The default is 06:00 UTC every Sunday."
  type        = string
  default     = "cron(0 6 ? * SUN *)"
}

variable "notification_email" {
  description = "Address that receives an email when the weekly export succeeds or fails. Required when enable_weekly_job is true."
  type        = string
  default     = ""
}

variable "force_destroy" {
  description = "Allow terraform destroy to delete the bucket even when copies are in it. Leave false on a real account."
  type        = bool
  default     = false
}
