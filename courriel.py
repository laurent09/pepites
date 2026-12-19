#!/usr/bin/env python3
"""Envoi d'e-mails (lien « mot de passe oublié ») par Brevo (ou Gmail), port 465 chiffré.
Les accès sont dans /etc/pepites-mail.env, posé par Laurent lui-même (jamais lu par Claude Code) :
  SMTP_HOTE=smtp-relay.brevo.com   SMTP_USER=identifiant SMTP   SMTP_MDP=clé SMTP   SMTP_DE=adresse d'envoi (ex. alertes@bar-lembuscade.fr)
  (sans SMTP_HOTE : Gmail ; sans SMTP_DE : l'adresse d'envoi est SMTP_USER)"""
import os, smtplib, ssl
from email.message import EmailMessage
from email.utils import formataddr

def pret():
    return bool(os.environ.get("SMTP_USER") and os.environ.get("SMTP_MDP"))

def envoyer(dest, sujet, texte):
    m = EmailMessage()
    m["From"] = formataddr(("Pépites Lolo Alertes", os.environ.get("SMTP_DE") or os.environ["SMTP_USER"]))
    m["To"] = dest
    m["Subject"] = sujet
    m.set_content(texte)
    with smtplib.SMTP_SSL(os.environ.get("SMTP_HOTE", "smtp.gmail.com"), 465, context=ssl.create_default_context(), timeout=30) as s:
        s.login(os.environ["SMTP_USER"], os.environ["SMTP_MDP"])
        s.send_message(m)
