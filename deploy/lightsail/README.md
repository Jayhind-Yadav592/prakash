# AWS Lightsail ($7/Month Starter VPS) Deployment Guide — PRC SURGICAL

## 1. Instance Specs (Fixed $7/month Plan)
- **OS:** Linux/Unix -> **OS Only -> Ubuntu 24.04 LTS**
- **Plan:** **$7 USD / month** (1 GB RAM, 2 vCPUs, 40 GB SSD, 2 TB Data Transfer)
- **Region:** `ap-south-1` (Mumbai) or `ap-southeast-1` (Singapore) behind Cloudflare Global Proxy.
- **Networking (Lightsail Firewall):** Keep IPv4 **Static IP** attached and open ports `22` (SSH), `80` (HTTP), and `443` (HTTPS).

## 2. First-Time Provisioning (One Command on Server)
SSH into your Ubuntu instance and run:
```bash
sudo bash -c "curl -fsSL https://raw.githubusercontent.com/Jayhind-Yadav592/prakash/main/deploy/lightsail/setup_server.sh | bash"
```
*(Or clone `https://github.com/Jayhind-Yadav592/prakash.git` and run `sudo bash deploy/lightsail/setup_server.sh`.)*

Then edit `/etc/prcsurgical/prcsurgical.env` (`sudo nano /etc/prcsurgical/prcsurgical.env`) and paste your rotated Neon `DATABASE_URL`, `CLOUDINARY_URL`, `ALLOWED_HOSTS`, `CSRF_TRUSTED_ORIGINS`, and `SITE_BASE_URL` cleanly on the server, then finish deployment:
```bash
sudo -u prcsurgical bash /var/www/prcsurgical/app/deploy/lightsail/deploy.sh
```

## 3. HTTPS + Cloudflare (`Full (strict)`)
1. Point your domain's DNS (`A` record -> Lightsail Static IP) in Cloudflare with **Proxy ON (Orange Cloud)**.
2. Either generate a **Cloudflare Origin Certificate** (place PEM/KEY in `/etc/ssl/certs/prcsurgical-origin.pem` and `/etc/ssl/private/prcsurgical-origin.key` and uncomment the `443` block in `/etc/nginx/sites-available/prcsurgical`) OR temporarily pause proxy and run `sudo certbot --nginx -d yourdomain.com`.
3. Update `/etc/prcsurgical/prcsurgical.env`: set `SECURE_SSL_REDIRECT=True`, `SITE_BASE_URL=https://yourdomain.com`, `ALLOWED_HOSTS=yourdomain.com,www.yourdomain.com`, `CSRF_TRUSTED_ORIGINS=https://yourdomain.com,https://www.yourdomain.com`, and restart Gunicorn (`sudo systemctl restart prcsurgical`).

## 4. Automated GitHub CI/CD (`.github/workflows/deploy-lightsail.yml`)
Every push to `main` automatically runs Django security/SEO tests (`catalogue.tests`, `catalogue.test_security`, `catalogue.test_seo`).
To enable automatic SSH deploy to Lightsail from GitHub Actions, add **3 Repository Secrets** under **GitHub Repo -> Settings -> Secrets and variables -> Actions**:
- `LIGHTSAIL_HOST`: your Lightsail Static IP
- `LIGHTSAIL_USER`: `prcsurgical` (or `ubuntu`)
- `LIGHTSAIL_SSH_KEY`: private key for SSH deploy user
