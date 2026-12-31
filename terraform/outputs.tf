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

output "secret_name" {
  value = try(aws_secretsmanager_secret.confluence[0].name, null)
}

output "state_machine_arn" {
  value = try(aws_sfn_state_machine.weekly[0].arn, null)
}

output "notification_email" {
  value = var.enable_weekly_job ? var.notification_email : null
}

output "confirm_subscription" {
  value = var.enable_weekly_job ? "Open the AWS email sent to ${var.notification_email} and confirm the subscription. Alerts are not delivered until that link is clicked." : null
}

output "run_once_hint" {
  value = var.enable_weekly_job ? "aws stepfunctions start-execution --state-machine-arn ${aws_sfn_state_machine.weekly[0].arn}\nWork Mac: gds aws <account-role> -- aws stepfunctions start-execution --state-machine-arn ${aws_sfn_state_machine.weekly[0].arn}" : "Weekly job is off. Set enable_weekly_job = true when you are ready."
}
