variable "aws_region" {
  description = "AWS bölgesi (varsayılan eu-north-1 Stockholm; eu-central-1 Frankfurt vb. olarak değiştirilebilir)."
  type        = string
  default     = "eu-north-1"
}

variable "project_name" {
  description = "EC2, Security Group, Key Pair ve Elastic IP adlandırma öneki."
  type        = string
  default     = "sanal-portfoy"
}

variable "instance_type" {
  description = "EC2 sunucu tipi (t3.micro 1 GiB RAM olduğu için npm run build sırasında yetersiz kalır; varsayılan t3.small 2 GiB)."
  type        = string
  default     = "t3.small"
}

variable "root_volume_size_gb" {
  description = "EBS gp3 kök disk boyutu (GiB)."
  type        = number
  default     = 20

  validation {
    condition     = var.root_volume_size_gb >= 16
    error_message = "root_volume_size_gb en az 16 GiB olmalıdır."
  }
}

variable "allowed_ssh_cidr" {
  description = "SSH (22) erişimine izin verilecek CIDR bloğu. Boş bırakılırsa https://checkip.amazonaws.com üzerinden anlık public IP alınıp /32 olarak açılır."
  type        = string
  default     = ""

  validation {
    condition     = var.allowed_ssh_cidr == "" || can(cidrnetmask(var.allowed_ssh_cidr))
    error_message = "allowed_ssh_cidr boş olmalı veya geçerli bir CIDR bloğu (ör. 1.2.3.4/32) olmalıdır."
  }
}

variable "enable_http3_udp" {
  description = "Caddy HTTP/3 için UDP 443 portunu açar."
  type        = bool
  default     = true
}

variable "existing_key_name" {
  description = "AWS'de zaten kayıtlı bir EC2 Key Pair adı verilmek istenirse kullanılır; boşsa Terraform RSA 4096 anahtar üretip deploy/terraform/keys/<project_name>-key.pem olarak kaydeder."
  type        = string
  default     = ""
}

variable "custom_domain" {
  description = "Boş bırakılırsa çıktılarda <tireli-elastic-ip>.sslip.io kullanılır; özel alan adı girilirse o kullanılır."
  type        = string
  default     = ""
}

variable "git_repo_url" {
  description = "Sunucuda klonlanacak Git deposu adresi."
  type        = string
  default     = "https://github.com/Kkocaoglan/EngineeringDesignProject.git"
}

variable "git_branch" {
  description = "Sunucuda klonlanacak dal veya etiket (ör. main veya v1.0.0)."
  type        = string
  default     = "main"
}
