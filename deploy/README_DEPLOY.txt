DEPLOY TO A VPS (Ubuntu 22.04/24.04 or Debian 12) - ONE COMMAND
1) Upload this whole folder to the server (scp / WinSCP) and, if you migrate, put your old pipeline.db (+ attachments/ folder) inside it.
2) On the server:
     sudo bash deploy/install.sh                                                   # HTTP, via server IP
     sudo DOMAIN=pipeline.yourdomain.com EMAIL=you@mail.com bash deploy/install.sh # HTTPS (DNS A record must point to the server first)
3) Cloud console: open inbound TCP 80 and 443 (Oracle: VCN > Security List > Ingress rules; Google Cloud: VPC firewall / tags http-server, https-server; AWS: Security Group).
Update later: upload new files to a NEW folder (without pipeline.db), then:  sudo bash deploy/update.sh
Data location on server: /opt/pipeline_app/pipeline.db and /opt/pipeline_app/attachments/ ; backups: /var/backups/pipeline (daily 02:00) - copy them off the server regularly.
Logs: journalctl -u pipeline -f
