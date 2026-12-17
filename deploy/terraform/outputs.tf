output "aws_region" {
  description = "Altyapinin kuruldugu AWS bolgesi"
  value       = var.aws_region
}

output "instance_id" {
  description = "EC2 sunucu kimligi"
  value       = aws_instance.app.id
}

output "public_ip" {
  description = "Sunucuya bagli sabit Elastic IP"
  value       = local.public_ip
  depends_on  = [aws_eip_association.app]
}

output "ssh_allowed_cidr" {
  description = "22 numarali SSH portuna izin verilen IP blogu"
  value       = local.ssh_cidr
}

output "site_address" {
  description = "Caddy SITE_ADDRESS degeri"
  value       = local.site_address
  depends_on  = [aws_eip_association.app]
}

output "site_url" {
  description = "Canli HTTPS web adresi"
  value       = "https://${local.site_address}"
  depends_on  = [aws_eip_association.app]
}

output "private_key_path" {
  description = "SSH baglantisinda kullanilacak ozel anahtar dosyasi"
  value       = local.private_key_path
}

output "ssh_command" {
  description = "Sunucuya baglanmak icin hazir SSH komutu"
  value       = "ssh -i ${local.private_key_path} ubuntu@${local.public_ip}"
  depends_on  = [aws_eip_association.app]
}

output "remote_deploy_command" {
  description = "Sunucuya SSH ile baglandiktan sonra calistirilacak tek satir kurulum komutu"
  value       = "git clone --branch ${var.git_branch} ${var.git_repo_url} EngineeringDesignProject && cd EngineeringDesignProject && bash deploy/setup.sh ${local.site_address}"
  depends_on  = [aws_eip_association.app]
}

output "post_deploy_commands" {
  description = "Kurulum sonrasi demo verisi, mutabakat ve ilk yedek komutlari"
  value       = <<-EOT
    # Not: setup.sh Docker kurduysa once 'exit' yapip SSH ile tekrar baglanin (sudo gerekmemesi icin).
    docker compose -f docker-compose.yml -f docker-compose.prod.yml exec backend python -m app.seed_demo
    docker compose -f docker-compose.yml -f docker-compose.prod.yml exec backend python -m app.reconcile
    bash ops/backup.sh
  EOT
}
