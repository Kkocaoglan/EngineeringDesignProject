# Terraform ile AWS EC2 Canlıya Alma Rehberi (Hibrit Kurulum)

Bu klasör, `Sanal Portföy` uygulamasını tek bir AWS EC2 (`Ubuntu 24.04`, `t3.small`) sunucusunda yayınlamak için gereken AWS altyapısını (EC2, Elastic IP, Security Group ve SSH anahtarı) **tek komutla** oluşturur. Varsayılan bölge **`eu-north-1` (Stockholm)** olarak ayarlıdır; istersen `eu-central-1` (Frankfurt) gibi başka bir bölgeye de çekebilirsin.

> Bu yapı **hibrit** çalışır: Terraform AWS kaynaklarını kurar, ardından senin terminalinden vereceği hazır SSH ve kurulum komutlarıyla uygulama sunucuya kurulur.

---

## Ön Koşullar

1. **AWS kimliği doğrulaması hazır olmalı:**
   ```powershell
   aws sts get-caller-identity
   ```
   *(Henüz tanımlı değilse `aws configure` ile IAM Access Key / Secret Key ve varsayılan bölge olarak `eu-north-1` gir.)*
2. **Terraform kurulu olmalı** (`>= 1.6.0`):
   ```powershell
   terraform version
   ```
3. **Canlıda görmek istediğin kod `main` dalında (veya `git_branch` ile belirttiğin dal/etikette) olmalı:**
   Sunucu `git clone` ile doğrudan GitHub'daki dalı çeker; yerel değişikliklerini ve arayüz güncellemelerini `main`'e birleştirip push'lamış ol.

---

## 1. Adım: AWS Altyapısını Oluşturma (~2–3 dk)

```powershell
cd deploy/terraform
terraform init
terraform apply
```

Onay istendiğinde `yes` yaz. Terraform otomatik olarak şunları yapar:
- Anlık genel IP adresini (`https://checkip.amazonaws.com`) okuyup **22 (SSH)** portunu yalnızca senin IP'ne açar.
- **80 (HTTP)** ve **443 (HTTPS + HTTP/3 UDP)** portlarını herkese açar; `5432`, `8000` ve `5173` portlarını kapalı tutar.
- 4096-bit RSA SSH anahtarı üretip `deploy/terraform/keys/sanal-portfoy-key.pem` dosyasına kaydeder (`.gitignore` içinde olduğu için Git'e girmez).
- `t3.small` (2 GiB RAM, 20 GiB şifreli `gp3` disk) Ubuntu 24.04 EC2 sunucusu ve sabit **Elastic IP** oluşturur; ilk açılışta Docker derlemelerinin bellekten düşmemesi için otomatik **2 GiB swap** (`/swapfile`) tanımlar.

---

## 2. Adım: SSH İzinlerini Ayarlama ve Sunucuya Bağlanma

Windows OpenSSH, kalıtım (inherited) izni olan `.pem` dosyalarını güvenlik gerekçesiyle reddeder. Bağlanmadan önce **bir kez** aşağıdaki izin komutunu çalıştır:

- **Windows PowerShell:**
  ```powershell
  icacls keys\sanal-portfoy-key.pem /inheritance:r /grant:r "$($env:USERNAME):(R)"
  ```
- **Git Bash / macOS / Linux:**
  ```bash
  chmod 400 keys/sanal-portfoy-key.pem
  ```

Ardından Terraform'un ürettiği hazır SSH komutunu yazdır ve çalıştır:

```powershell
terraform output -raw ssh_command
```

Örnek çıktı:
```text
ssh -i keys/sanal-portfoy-key.pem ubuntu@13.48.xx.xx
```

*(Yeni açılan EC2'nin SSH servisi 20–30 sn içinde hazır olur; ilk bağlantıda `yes` yazıp onayla.)*

---

## 3. Adım: Sunucuda Uygulamayı Kurma (~10–12 dk)

Başka bir terminalde (veya bağlanmadan önce kopyalamak için) sunucuda çalıştırılacak tek satır kurulum komutunu al:

```powershell
terraform output -raw remote_deploy_command
```

Bu komutu SSH ile girdiğin `ubuntu@...` sunucusuna yapıştırıp çalıştır. Komut:
1. Repoyu klonlar,
2. `bash deploy/setup.sh <ip-tireli>.sslip.io` betiğini çalıştırır,
3. Docker'ı kurar, güçlü `.env` üretir, Binance erişimini test eder, imajları derler ve Caddy ile otomatik HTTPS sertifikasını alır.

Kurulum bittikten sonra `docker` grubunun geçerli olması için bir kez `exit` yazıp SSH ile tekrar bağlan, ardından demo verisini, hesap mutabakatını ve ilk yedeği çalıştır (`terraform output post_deploy_commands` ile de görebilirsin):

```bash
exit
# ardından kendi bilgisayarındaki ssh_command ile tekrar bağlan
cd ~/EngineeringDesignProject
docker compose -f docker-compose.yml -f docker-compose.prod.yml exec backend python -m app.seed_demo
docker compose -f docker-compose.yml -f docker-compose.prod.yml exec backend python -m app.reconcile
bash ops/backup.sh
```

Artık tarayıcıdan `terraform output -raw site_url` adresini (`https://<ip-tireli>.sslip.io`) kilit simgesiyle açabilirsin.

---

## Sık Karşılaşılan Durumlar

### Ev veya okul interneti değişti, SSH bağlanmıyor
IP değiştiğinde güvenlik grubundaki `22` kuralını güncellemek için `deploy/terraform` klasöründe sadece tekrar şunu çalıştır:
```powershell
terraform apply
```
Terraform yeni IP'ni okuyup sadece Security Group kuralını günceller; sunucuyu yeniden başlatmaz.

### `eu-north-1` IP'si Binance'ten `451` alırsa
`setup.sh` Binance erişimini otomatik test eder. Nadiren denk gelen bir IP bloğu `451` alırsa:
1. **Hızlı IP yenileme:**
   ```powershell
   terraform apply -replace="aws_eip.app"
   ```
   Yeni Elastic IP'yi sunucudaki `.env` (`SITE_ADDRESS` ve `FRONTEND_ORIGIN`) içinde güncelleyip `docker compose -f docker-compose.yml -f docker-compose.prod.yml up -d --force-recreate` çalıştır.
2. **Garantili B planı (10 sn):** Sunucuda `.env` dosyasında `MARKET_SOURCE=replay` yapıp backend'i yeniden oluştur:
   ```bash
   docker compose -f docker-compose.yml -f docker-compose.prod.yml up -d --force-recreate backend
   ```

### Özel alan adı kullanmak istersen
Alan adının `A` kaydını `terraform output -raw public_ip` adresine yönlendir, `terraform.tfvars` dosyasına `custom_domain = "ornek.alanadin.com"` ekle ve kurulumu o alan adıyla çalıştır.

### Demodan sonra sıfır maliyetle kapatma
Önce sunucudan güncel yedeği indir (isteğe bağlı), ardından tüm AWS kaynaklarını (EC2 + disk + Elastic IP) tek seferde temizle:
```powershell
cd deploy/terraform
terraform destroy
```
> **Not:** `terraform destroy` çalışmazsa unutulan Elastic IP veya EBS disk küçük de olsa ücret yazmaya devam edebilir; işin bitince mutlaka `destroy` ile temizle.
