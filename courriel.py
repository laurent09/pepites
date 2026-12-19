#!/usr/bin/env python3
"""Envoi d'e-mails (lien « mot de passe oublié ») par le Gmail de Laurent.
Les accès sont dans /etc/pepites-mail.env, posé par Laurent lui-même (jamais lu par Claude Code) :
  SMTP_USER=adresse gmail   SMTP_MDP=mot de passe d'application Google   (SMTP_HOTE facultatif, défaut smtp.gmail.com)"""
import os, smtplib, ssl
from email.message import EmailMessage
from email.utils import formataddr

def pret():
    return bool(os.environ.get("SMTP_USER") and os.environ.get("SMTP_MDP"))

def envoyer(dest, sujet, texte):
    m = EmailMessage()
    m["From"] = formataddr(("Pépites Lolo Alertes", os.environ["SMTP_USER"]))
    m["To"] = dest
    m["Subject"] = sujet
    m.set_content(texte)
    with smtplib.SMTP_SSL(os.environ.get("SMTP_HOTE", "smtp.gmail.com"), 465, context=ssl.create_default_context(), timeout=30) as s:
        s.login(os.environ["SMTP_USER"], os.environ["SMTP_MDP"])
        s.send_message(m)
