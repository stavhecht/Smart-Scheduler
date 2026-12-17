variable "aws_region" {
  description = "AWS Region"
  type        = string
  default     = "eu-north-1"
}

variable "table_name" {
  description = "DynamoDB Table Name"
  type        = string
  default     = "SmartScheduler_V1"
}


variable "google_client_id" {
  type    = string
  default = "590649260340-qansuooma76qck2774fbsl45opj9qetv.apps.googleusercontent.com"
}

variable "google_client_secret" {
  type    = string
  sensitive = true
  default = ""
}

variable "gemini_api_key" {
  type      = string
  sensitive = true
  default   = ""
}
variable "frontend_url" {
  description = "Amplify frontend URL (used for CORS and Lambda FRONTEND_URL env var)"
  type        = string
  default     = "https://smart-scheduler-y1b64r.amplify.app"
}
