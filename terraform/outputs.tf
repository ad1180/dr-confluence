output "site_url" {
  description = "Open this in a browser. It will ask for the shared username and password."
  value       = "https://${aws_cloudfront_distribution.site.domain_name}/"
}

output "bucket_name" {
  value = aws_s3_bucket.site.bucket
}

output "basic_auth_username" {
  value = var.basic_auth_username
}

output "distribution_id" {
  value = aws_cloudfront_distribution.site.id
}

output "ecr_repository_url" {
  value = try(aws_ecr_repository.export[0].repository_url, null)
}

output "secret_name" {
  value = try(aws_secretsmanager_secret.confluence[0].name, null)
}

output "run_once_hint" {
  value = var.enable_daily_job ? "aws ecs run-task --cli-input-json file://run-task.generated.json" : "Daily job is off. Set enable_daily_job = true when you are ready."
}
