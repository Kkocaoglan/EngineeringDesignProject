provider "aws" {
  region = var.aws_region

  default_tags {
    tags = {
      Project   = var.project_name
      ManagedBy = "terraform"
    }
  }
}

data "http" "my_ip" {
  count = var.allowed_ssh_cidr == "" ? 1 : 0
  url   = "https://checkip.amazonaws.com"
}

data "aws_vpc" "default" {
  default = true
}

data "aws_ami" "ubuntu_24_04" {
  most_recent = true
  owners      = ["099720109477"]

  filter {
    name   = "name"
    values = ["ubuntu/images/hvm-ssd-gp3/ubuntu-noble-24.04-amd64-server-*"]
  }

  filter {
    name   = "virtualization-type"
    values = ["hvm"]
  }

  filter {
    name   = "architecture"
    values = ["x86_64"]
  }
}

locals {
  create_ssh_key   = var.existing_key_name == ""
  ssh_cidr         = var.allowed_ssh_cidr != "" ? var.allowed_ssh_cidr : "${chomp(data.http.my_ip[0].response_body)}/32"
  key_name         = local.create_ssh_key ? aws_key_pair.this[0].key_name : var.existing_key_name
  private_key_path = local.create_ssh_key ? local_sensitive_file.ssh_private_key[0].filename : "<mevcut-anahtar.pem>"
  public_ip        = aws_eip.app.public_ip
  site_address     = trimspace(var.custom_domain) != "" ? trimspace(var.custom_domain) : "${replace(local.public_ip, ".", "-")}.sslip.io"
}

resource "tls_private_key" "ssh" {
  count     = local.create_ssh_key ? 1 : 0
  algorithm = "RSA"
  rsa_bits  = 4096
}

resource "aws_key_pair" "this" {
  count      = local.create_ssh_key ? 1 : 0
  key_name   = "${var.project_name}-key"
  public_key = tls_private_key.ssh[0].public_key_openssh
}

resource "local_sensitive_file" "ssh_private_key" {
  count                = local.create_ssh_key ? 1 : 0
  content              = tls_private_key.ssh[0].private_key_pem
  filename             = "${path.module}/keys/${var.project_name}-key.pem"
  file_permission      = "0400"
  directory_permission = "0700"
}

resource "aws_security_group" "app" {
  name        = "${var.project_name}-sg"
  description = "Sadece SSH (My IP) ve HTTP/HTTPS (80, 443) portlarina izin verir"
  vpc_id      = data.aws_vpc.default.id

  ingress {
    description = "SSH"
    from_port   = 22
    to_port     = 22
    protocol    = "tcp"
    cidr_blocks = [local.ssh_cidr]
  }

  ingress {
    description = "HTTP (Caddy ACME ve HTTPS yonlendirmesi)"
    from_port   = 80
    to_port     = 80
    protocol    = "tcp"
    cidr_blocks = ["0.0.0.0/0"]
  }

  ingress {
    description = "HTTPS"
    from_port   = 443
    to_port     = 443
    protocol    = "tcp"
    cidr_blocks = ["0.0.0.0/0"]
  }

  dynamic "ingress" {
    for_each = var.enable_http3_udp ? [1] : []
    content {
      description = "HTTP/3 (QUIC)"
      from_port   = 443
      to_port     = 443
      protocol    = "udp"
      cidr_blocks = ["0.0.0.0/0"]
    }
  }

  egress {
    from_port   = 0
    to_port     = 0
    protocol    = "-1"
    cidr_blocks = ["0.0.0.0/0"]
  }

  tags = {
    Name = "${var.project_name}-sg"
  }
}

resource "aws_instance" "app" {
  ami                         = data.aws_ami.ubuntu_24_04.id
  instance_type               = var.instance_type
  key_name                    = local.key_name
  vpc_security_group_ids      = [aws_security_group.app.id]
  associate_public_ip_address = true

  root_block_device {
    volume_size           = var.root_volume_size_gb
    volume_type           = "gp3"
    encrypted             = true
    delete_on_termination = true
  }

  metadata_options {
    http_endpoint = "enabled"
    http_tokens   = "required"
  }

  user_data = <<-EOF
    #!/bin/bash
    set -e
    if [ ! -f /swapfile ]; then
      fallocate -l 2G /swapfile
      chmod 600 /swapfile
      mkswap /swapfile
      swapon /swapfile
      grep -q '/swapfile' /etc/fstab || echo '/swapfile none swap sw 0 0' >> /etc/fstab
    fi
  EOF

  tags = {
    Name = var.project_name
  }
}

resource "aws_eip" "app" {
  domain = "vpc"

  tags = {
    Name = "${var.project_name}-eip"
  }
}

resource "aws_eip_association" "app" {
  instance_id   = aws_instance.app.id
  allocation_id = aws_eip.app.id
}
