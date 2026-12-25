#!/usr/bin/env python3
"""Robot Telegram des pepites.
A chaque passage (toutes les minutes) :
  1. lance le scanner en mode alerte ;
  2. controle chaque nouveau candidat sur rugcheck : bloque les dangereux, publie les autres ;
  3. tient un journal : prix au moment de l'alerte, puis a 1 h, 6 h, 24 h, et le plus haut atteint ;
  4. une fois par jour (apres 20 h, heure de Paris), publie le bilan des alertes.
Les tokens bloques sont aussi suivis dans le journal, pour verifier que le blocage avait raison.
Usage : bot.py | bot.py --chats | bot.py --test | bot.py --bilan (affiche le bilan sans le publier)
Reglages : TELEGRAM_TOKEN, TELEGRAM_CHAT_ID, PEPITES_DIR (defaut /var/lib/pepites)."""
import secrets, html, json, os, statistics, sys, time, urllib.error, urllib.parse, urllib.request
from datetime import datetime, timedelta, timezone
import analyse, engouement, entrainement, scanner, securite, reglages, wallets

TOKEN = os.environ.get("TELEGRAM_TOKEN", "")
CHAT = os.environ.get("TELEGRAM_CHAT_ID", "")
DIR = os.environ.get("PEPITES_DIR", "/var/lib/pepites")
ETAT, JOURNAL = os.path.join(DIR, "etat.json"), os.path.join(DIR, "journal.json")
PASSAGES, ANALYSE = os.path.join(DIR, "passages.json"), os.path.join(DIR, "derniere_analyse.json")
OUBLI_APRES = 3 * 24 * 3600     # un token deja vu peut revenir apres 3 jours
SUIVI = 24 * 3600               # duree de suivi du prix apres l'alerte
try:
    from zoneinfo import ZoneInfo
    PARIS = ZoneInfo("Europe/Paris")
except Exception:
    PARIS = timezone(timedelta(hours=1))

def lire(path, defaut):
    try:
        with open(path) as f:
            return json.load(f)
    except (FileNotFoundError, ValueError):
        return defaut

def ecrire(path, data):
    with open(path + ".tmp", "w") as f:
        json.dump(data, f)
    os.replace(path + ".tmp", path)

def tg(method, **params):
    req = urllib.request.Request(f"https://api.telegram.org/bot{TOKEN}/{method}", data=urllib.parse.urlencode(params).encode())
    with urllib.request.urlopen(req, timeout=20) as r:
        return json.load(r)

# 🎨 Bande de couleur en tête de chaque message (demande de Laurent du 25/12 : « de la couleur pour tout différencier »).
# Telegram ne permet pas de choisir la couleur du fond d'un message : le cadre prend toujours la couleur du robot.
# Alors la 1re ligne est une bande de carrés colorés, différente pour chaque sorte de message.
BANDES = (("🟡", "🟨" * 3), ("🟢", "🟩" * 3), ("🔵", "🟦" * 3), ("🟣", "🟪" * 3), ("🟤", "🟫" * 3),   # nouvelles alertes : couleur pleine
          ("🟩🟩", "🟩⬜🟩"), ("🟧🟧", "🟧⬜🟧"), ("🟥🟥", "🟥⬜🟥"),                                      # suivi d'une alerte : couleur + blanc
          ("🛒", "⬛🟦⬛"), ("🟩 🤖", "⬛🟩⬛"), ("🟥 🤖", "⬛🟥⬛"), ("⏭", "⬛⬜⬛"),                          # robot d'achat : noir + couleur
          ("⚠️", "🟥🟧🟥"), ("⛔", "🟥🟧🟥"),                                                               # problème
          ("🔬", "🟪⬜🟪"))                                                                              # analyse d'un token

# 🖼 Vrai fond de couleur (choix D de Laurent, 25/12) : le message part comme une IMAGE de couleur, avec le texte en dessous
# (légende : liens et adresse restent copiables). Si l'image ne peut pas partir, ou si le texte est trop long, bande B ci-dessus.
FONDS = (("🟡", (245, 197, 24), "plein"), ("🟢", (34, 197, 94), "plein"), ("🔵", (59, 130, 246), "plein"),
         ("🟣", (168, 85, 247), "plein"), ("🟤", (161, 98, 7), "plein"),
         ("🟩🟩", (22, 163, 74), "suivi"), ("🟧🟧", (249, 115, 22), "suivi"), ("🟥🟥", (220, 38, 38), "suivi"),
         ("🛒", (59, 130, 246), "robot"), ("🟩 🤖", (22, 163, 74), "robot"), ("🟥 🤖", (220, 38, 38), "robot"),
         ("⏭", (148, 163, 184), "robot"), ("⚠️", (234, 88, 12), "plein"), ("⛔", (220, 38, 38), "plein"),
         ("🔬", (168, 85, 247), "suivi"))

def fond(texte):
    for debut, coul, motif in sorted(FONDS, key=lambda x: -len(x[0])):
        if texte.startswith(debut):
            return coul, motif
    return None

def png_fond(coul, motif, w=960, h=96):
    """Image PNG d'une couleur (sans aucune bibliothèque) : plein ; suivi = rayures avec du blanc ; robot = bloc noir à gauche."""
    import struct, zlib
    c, blanc, noir = bytes(coul), bytes((255, 255, 255)), bytes((17, 17, 17))
    if motif == "suivi":
        ligne = b"".join((c if (x // 48) % 2 == 0 else bytes(min(255, v + (255 - v) * 3 // 4) for v in coul)) * 48 for x in range(0, w, 48))
    elif motif == "robot":
        ligne = noir * (w // 6) + c * (w - w // 6)
    else:
        ligne = c * w
    brut = b"".join(b"\x00" + ligne for _ in range(h))
    bloc = lambda t, d: struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xffffffff)
    return (b"\x89PNG\r\n\x1a\n" + bloc(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
            + bloc(b"IDAT", zlib.compress(brut, 9)) + bloc(b"IEND", b""))

def tg_photo(params, coul, motif):
    """sendPhoto : la 1re fois on envoie l'image, ensuite on réutilise son identifiant Telegram (rien à renvoyer)."""
    cache_f = os.path.join(DIR, "tg_fonds.json")
    cle = f"{coul}-{motif}"
    try:
        cache = json.load(open(cache_f))
    except Exception:
        cache = {}
    if cache.get(cle):
        r = tg("sendPhoto", photo=cache[cle], **params)
    else:
        limite = "pepites" + secrets.token_hex(8)
        corps = b""
        for k, v in params.items():
            corps += f"--{limite}\r\nContent-Disposition: form-data; name=\"{k}\"\r\n\r\n".encode() + str(v).encode() + b"\r\n"
        corps += (f"--{limite}\r\nContent-Disposition: form-data; name=\"photo\"; filename=\"fond.png\"\r\nContent-Type: image/png\r\n\r\n".encode()
                  + png_fond(coul, motif) + f"\r\n--{limite}--\r\n".encode())
        req = urllib.request.Request(f"https://api.telegram.org/bot{TOKEN}/sendPhoto", data=corps,
                                     headers={"Content-Type": f"multipart/form-data; boundary={limite}"})
        with urllib.request.urlopen(req, timeout=30) as rep:
            r = json.load(rep)
        try:
            cache[cle] = r["result"]["photo"][-1]["file_id"]
            ecrire(cache_f, cache)
        except Exception:
            pass
    return r

def bande(texte):
    if not texte or texte.startswith(tuple(b for _, b in BANDES)):   # déjà une bande
        return texte
    for debut, b in sorted(BANDES, key=lambda x: -len(x[0])):
        if texte.startswith(debut):
            return b + "\n" + texte
    return texte

def cadre(texte):
    """Met le message dans une citation : Telegram l'affiche dans un cadre colore avec une barre a gauche."""
    try:
        actif = reglages.lire().get("cadre_couleur", True)
    except Exception:
        actif = True
    if texte and not texte.startswith("<blockquote"):
        texte = bande(texte)
    if not actif or not texte or len(texte) > 4000 or texte.startswith("<blockquote"):
        return texte
    return "<blockquote>" + texte + "</blockquote>"

def send(text, reply_to=None, boutons=None, image=True):
    f = fond(text) if image and text else None
    try:
        actif_img = reglages.lire().get("tg_fond_image", True)
    except Exception:
        actif_img = True
    if f and actif_img:
        try:
            leg = text if not reglages.lire().get("cadre_couleur", True) or len(text) > 990 else "<blockquote>" + text + "</blockquote>"
            if len(leg) <= 1024:
                p = {"chat_id": CHAT, "caption": leg, "parse_mode": "HTML"}
                if reply_to:
                    p.update(reply_to_message_id=reply_to, allow_sending_without_reply="true")
                if boutons:
                    p["reply_markup"] = json.dumps({"inline_keyboard": [[{"text": t, "url": u}] for t, u in boutons]}, ensure_ascii=False)
                r = tg_photo(p, *f)
                if r.get("ok"):
                    return r
        except Exception as e:
            print(f"fond image : {type(e).__name__}", flush=True)   # secours : message texte avec la bande de couleur
    p = {"chat_id": CHAT, "text": cadre(text), "parse_mode": "HTML", "disable_web_page_preview": "true"}
    if reply_to:
        p.update(reply_to_message_id=reply_to, allow_sending_without_reply="true")
    if boutons:   # [(texte, lien)] : boutons sous le message
        p["reply_markup"] = json.dumps({"inline_keyboard": [[{"text": t, "url": u}] for t, u in boutons]}, ensure_ascii=False)
    return tg("sendMessage", **p)

def ligne_securite(sec):
    i = sec["infos"]
    if sec["ok"] is None:
        return "🛡 Sécurité : <b>non vérifiée</b> (Rugcheck ne répond pas), vérifie toi-même"
    if "top10" not in i:
        return "🛡 Sécurité : <b>non vérifiée</b> (contrôle coupé), vérifie toi-même"
    txt = f"🛡 Sécurité ✅ · les 10 plus gros ont {i['top10']:.0f} %" + (f" · {i['detenteurs']} détenteurs" if i.get("detenteurs") else " (contrôle simplifié)")
    if sec["alertes"]:
        txt += "\n⚠️ " + html.escape(" · ".join(sec["alertes"]))
    return txt

def boutons_achat(addr, cfg):
    """Bouton vers Jupiter (le site d'echange officiel de Solana) : chacun achete avec SON wallet, le robot ne touche a rien."""
    if not cfg.get("bouton_achat"):
        return None
    return [("⚡ Acheter sur Jupiter (ton wallet)", "https://jup.ag/swap/SOL-" + urllib.parse.quote(addr, safe=""))]

def demande_achat(t, now):
    """Depose une demande pour le robot d'achat (service pepites-achat). Il decide selon ses reglages."""
    d = os.path.join(DIR, "achats", "demandes")
    if not os.path.isdir(d):
        return
    try:
        f = os.path.join(d, f"{int(now)}_{t['addr']}.json")
        with open(f + ".tmp", "w") as fh:
            json.dump({"addr": t["addr"], "symbol": t["symbol"], "tag": t["tag"], "t": now, "url": t.get("url")}, fh)
        os.replace(f + ".tmp", f)
    except OSError as e:
        print(f"demande d'achat {t['symbol']} : {e}")

# Code couleur : un rond par categorie (nouvelles alertes), un carre pour le suivi
COULEURS = {"TOT (<100k)": ("🟡", "TÔT", "nouveau token qui démarre"),
            "LANCE": ("🟢", "LANCÉ", "token jeune qui décolle déjà"),
            "REVEIL": ("🔵", "RÉVEIL", "vieux token qui repart d'un coup")}
LEGENDE = ("🟡 tôt · 🟢 lancé · 🔵 réveil · 🟣 guetteur (test) · 🟤 tendance (test)\n"
           "🟩 gain · 🟧 ça retombe · 🟥 chute/rug · 🛒 robot d'achat")

def rond(tag):
    return COULEURS.get(tag, ("⚪", tag, ""))[0]

def xx(v):
    """x2.05 -> « ×2,05 » (format francais, lisible sur telephone)."""
    return "×" + (f"{v:.0f}" if v >= 10 or v == int(v) else f"{v:.2f}".replace(".", ","))

def duree(h):
    return f"{h * 60:.0f} min" if h < 1 else f"{h:.0f} h" if h < 48 else f"{h / 24:.0f} jours"

def pc(v):
    return "?" if v is None else f"{'+' if v >= 0 else '−'}{abs(v):.0f} %"

def fmt(t, sec):
    """Message d'alerte : l'essentiel en haut, une info par ligne."""
    e = html.escape
    c, nom, quoi = COULEURS.get(t["tag"], ("⚪", t["tag"], ""))
    o = [f"{c}{c}{c} <b>{nom}</b> — {quoi}", f"💎 <b>{e(t['symbol'])}</b>"
         + (f"   ⭐ <b>{t['note']}/100</b>" if t.get("note") is not None else ""), ""]
    o.append(f"💰 Vaut <b>{scanner.fmt_usd(t['mc'])}</b> · créé il y a {duree(t['age_h'])}")
    o.append(f"📈 Prix : <b>{pc(t['h1p'])}</b> sur 1 h · {pc(t['h24p'])} sur 24 h")
    if t["tag"] == "REVEIL" and t.get("vol"):
        o.append(f"🔊 Volume de la dernière heure : {xx(t.get('vh1', 0) / (t['vol'] / 24))} une heure normale")
    if t.get("det_rythme") is not None:
        o.append(f"👥 <b>+{t['det_rythme']:.0f}</b> nouveaux détenteurs par heure")
    if t.get("mode"):
        o.append(f"🔥 Thème à la mode : « {e(t['mode']['mot'])} »")
    o.append(ligne_securite(sec))
    if t.get("risque"):
        o += ["", f"⚠️⚠️ <b>RISQUÉ</b> — les 10 plus gros ont <b>{t['risque']:.0f} %</b>",
              "👉 Aller-retour rapide seulement : sors vite au moindre doute."]
    o += ["", f"📊 <a href=\"{e(t['url'])}\">DexScreener</a> · 🛡 <a href=\"https://rugcheck.xyz/tokens/{e(t['addr'])}\">Rugcheck</a>"
              f" · 🫧 <a href=\"https://app.bubblemaps.io/sol/token/{e(t['addr'])}\">Bubblemaps</a>",
          f"<code>{e(t['addr'])}</code>",
          "<i>👉 Petite mise seulement. Revends la moitié à ×2 pour récupérer ta mise.</i>"]
    return "\n".join(o)

def marches(addrs):
    """Prix USD et liquidite actuels de chaque token (paire la plus liquide). Absent = plus aucun marche."""
    res = {}
    addrs = list(addrs)
    for i in range(0, len(addrs), 30):
        for p in scanner.get("/tokens/v1/solana/" + ",".join(addrs[i:i + 30])):
            a, l = p["baseToken"]["address"], (p.get("liquidity") or {}).get("usd") or 0
            if a in addrs and l >= res.get(a, (0, -1))[1]:
                res[a] = (float(p.get("priceUsd") or 0), l)
        time.sleep(0.3)
    return res

def prix_actuels(addrs):
    """Prix USD actuel de chaque token. 0 si le token n'a plus de marche."""
    m = marches(addrs)
    return {a: m.get(a, (0.0, 0))[0] for a in addrs}

def fmt_sortie(j, genre, v, liq, cfg):
    """Message de suivi : quoi, combien, et quoi faire."""
    e = html.escape
    nom = e(j["symbol"])
    m = int((time.time() - j["t0"]) / 60)
    depuis = f"{m} min" if m < 60 else f"{m // 60} h {m % 60:02d}" if m < 48 * 60 else f"{m // 1440} jours"
    top = j.get("pmax", j["p0"]) / j["p0"] if j.get("p0") else 0
    if genre == "rug":
        o = [f"🟥🟥 <b>RUG — {nom}</b>", "L'argent du token a été retiré "
             f"(liquidité −{100 * (1 - liq / j['liq0']):.0f} %).", "👉 <b>Vends tout de suite</b> si c'est encore possible."]
    elif genre == "chute":
        o = [f"🟥🟥 <b>CHUTE — {nom}</b>", f"Il vaut <b>{xx(v)}</b> le prix de l'alerte (−{100 * (1 - v):.0f} %).",
             "👉 Coupe la perte, ou garde une toute petite mise en sachant qu'elle peut aller à zéro."]
    elif genre == "retombe":
        o = [f"🟧🟧 <b>ÇA RETOMBE — {nom}</b>", f"Il était monté à {xx(top)}, il est revenu à <b>{xx(v)}</b>.",
             "👉 Si tu n'as pas encore encaissé, sécurise le reste maintenant."]
    else:
        o = [f"🟩🟩 <b>{xx(float(genre))} ATTEINT — {nom}</b>", f"Il vaut <b>{xx(v)}</b> le prix de l'alerte. 🎉",
             "👉 Vends la moitié : ta mise est récupérée, le reste est du bonus." if genre == cfg["sortie_x"]
             else "👉 Sécurise encore une partie des gains."]
    o.append(f"<i>Alerte il y a {depuis}</i> · <a href=\"{e(j.get('url') or '')}\">DexScreener</a>")
    return "\n".join(o)

def sorties(journal, now, cfg, res):
    """Messages de sortie : chaque type une seule fois par alerte, pour les tokens publies."""
    if not cfg["sortie_actif"]:
        return
    for j in journal:
        # "liq0" n'existe que pour les alertes publiees depuis l'arrivee des alertes de sortie :
        # les plus anciennes ne recoivent pas de messages en rafale le jour de la mise a jour.
        if (not j.get("publie") or "liq0" not in j or now - j["t0"] > cfg["sortie_jours"] * 86400
                or j["addr"] not in res):
            continue
        p, liq = res[j["addr"]]
        faits = j.setdefault("sorties", [])
        deja = {s["genre"] for s in faits}
        v = p / j["p0"] if j["p0"] else 0
        envoyer = []
        rug = j.get("liq0") and liq < j["liq0"] * (1 - cfg["sortie_rug"] / 100) and "rug" not in deja
        if rug and not j.get("rug_suspect"):
            # 1re fois : on attend le passage suivant. Un token qui change de bourse (pump.fun -> PumpSwap)
            # perd sa liquidite quelques minutes, le temps que la nouvelle bourse apparaisse : ce n'est pas un rug.
            j["rug_suspect"] = now
            continue
        if not rug:
            j.pop("rug_suspect", None)
        if rug:
            envoyer.append("rug")
        else:
            paliers = [cfg["sortie_x"]] + [m for m in (5, 10, 50, 100) if m > cfg["sortie_x"]]
            atteints = [m for m in paliers if v >= m and str(m) not in deja]
            if atteints:
                envoyer.append(max(atteints))          # seulement le plus haut palier atteint
                deja.update(str(m) for m in atteints)
                faits.extend({"genre": str(m), "t": now, "x": round(v, 2), "muet": True}
                             for m in atteints if m != max(atteints))
            if v <= 1 - cfg["sortie_chute"] / 100 and "chute" not in deja and "rug" not in deja:
                envoyer.append("chute")
            if (j.get("pmax", 0) >= cfg["sortie_x"] * j["p0"] and p <= 0.5 * j["pmax"]
                    and "retombe" not in deja and "rug" not in deja):
                envoyer.append("retombe")
        for g in envoyer:
            genre = g
            try:
                send(fmt_sortie(j, genre, v, liq, cfg), j.get("msg"))
                time.sleep(1)
            except Exception as e:
                print(f"sortie {j['symbol']} : {type(e).__name__}")
                continue
            faits.append({"genre": str(genre), "t": now, "x": round(v, 2)})
            print(f"SORTIE {j['symbol']} : {genre} (x{v:.2f})")

CHIFFRES = ["1️⃣", "2️⃣", "3️⃣", "4️⃣", "5️⃣", "6️⃣", "7️⃣", "8️⃣", "9️⃣", "🔟"]

def en_cours(journal, now, cfg):
    """Tokens publies encore vivants : moins de N jours, pas de chute, pas de rug."""
    out = []
    for j in journal:
        if not j.get("publie") or now - j["t0"] > cfg["sortie_jours"] * 86400 or not j["p0"]:
            continue
        genres = {s["genre"] for s in j.get("sorties", [])}
        if "rug" in genres or "chute" in genres:
            continue
        p = j.get("p_actuel")
        if p is None:
            continue
        v = p / j["p0"]
        if v <= 1 - cfg["sortie_chute"] / 100:
            continue
        if j.get("liq0") and (j.get("liq_actuelle") or 0) < j["liq0"] * (1 - cfg["sortie_rug"] / 100):
            continue
        out.append((v, j))
    out.sort(key=lambda x: x[0], reverse=True)
    return out

def texte_tableau(journal, now, cfg):
    e = html.escape
    lignes = en_cours(journal, now, cfg)
    heure = datetime.now(PARIS).strftime("%d/%m %H:%M")
    o = ["📌 <b>PÉPITES EN COURS</b>", f"<i>{heure} · ×1 = prix de l'alerte</i>", ""]
    if not lignes:
        o.append("Aucune pépite en cours pour l'instant. Le robot ajoute ici chaque token qu'il publie.")
    for i, (v, j) in enumerate(lignes[:25]):
        rang = CHIFFRES[i] if i < len(CHIFFRES) else f"{i + 1}."
        icone = "🚀" if v >= 2 else "📈" if v >= 1 else "📉"
        mc = (j.get("mc0") or 0) * v
        m = int((now - j["t0"]) / 60)
        age = f"{m} min" if m < 60 else f"{m // 60} h" if m < 48 * 60 else f"{m // 1440} j"
        top = j.get("pmax", j["p0"]) / j["p0"]
        o.append(f"{rond(j.get('tag'))} <a href=\"{e(j.get('url') or '')}\">{e(j['symbol'])}</a> {icone} <b>{xx(v)}</b>"
                 f" · {age}" + (f" · max {xx(top)}" if top >= 1.5 else ""))
    o += ["", f"<i>Un token sort de la liste s'il perd {cfg['sortie_chute']:g} %, en cas de rug, ou après {cfg['sortie_jours']:g} jours.</i>", "", LEGENDE]
    return "\n".join(o)

def erreur_tg(e):
    try:
        return json.loads(e.read().decode()).get("description", "")
    except Exception:
        return str(e)

def tableau(journal, now, cfg, etat):
    """Cree, met a jour et epingle le message « Pepites en cours »."""
    if not cfg["tableau_actif"]:
        return
    texte = texte_tableau(journal, now, cfg)
    corps = texte.split("\n", 2)[2]                    # sans la ligne d'heure : inutile d'editer si rien n'a change
    if corps == etat.get("tableau_corps") and now - etat.get("tableau_t", 0) < 3600:
        return
    mid = etat.get("tableau_id")
    if mid:
        try:
            tg("editMessageText", chat_id=CHAT, message_id=mid, text=cadre(texte), parse_mode="HTML",
               disable_web_page_preview="true")
            etat.update(tableau_corps=corps, tableau_t=now)
            return
        except urllib.error.HTTPError as e:
            d = erreur_tg(e)
            if "not modified" in d:
                etat.update(tableau_corps=corps, tableau_t=now)
                return
            print("tableau : message introuvable, on en cree un nouveau (" + d[:80] + ")")
    r = send(texte, image=False)   # le message épinglé est modifié ensuite : il reste en texte
    mid = ((r or {}).get("result") or {}).get("message_id")
    etat.update(tableau_id=mid, tableau_corps=corps, tableau_t=now)
    try:
        tg("pinChatMessage", chat_id=CHAT, message_id=mid, disable_notification="true")
        etat.pop("tableau_pin_erreur", None)
    except urllib.error.HTTPError as e:
        etat["tableau_pin_erreur"] = erreur_tg(e)[:200]
        print("tableau : impossible d'epingler (" + etat["tableau_pin_erreur"] + ")")

def suivre(journal, now, cfg=None):
    """Met a jour les prix des tokens suivis depuis moins de 24 h, et envoie les alertes de sortie."""
    cfg = cfg or reglages.lire()
    garde = cfg["sortie_jours"] * 86400
    actifs = [j for j in journal if not j.get("fini")]
    a_surveiller = [j for j in journal if j.get("publie") and now - j["t0"] <= garde]
    if not actifs and not a_surveiller:
        return
    res = marches({j["addr"] for j in actifs + a_surveiller})
    prix = {a: v[0] for a, v in res.items()}
    for j in a_surveiller:
        if j["addr"] in prix:
            j["pmax"] = max(j.get("pmax", j["p0"]), prix[j["addr"]])
            j["p_actuel"], j["liq_actuelle"] = res[j["addr"]]
            try:
                ev = entrainement.avancer(j, res[j["addr"]][0], res[j["addr"]][1], now, cfg)
                if cfg.get("methodes_telegram") and wallets.detail(cfg):
                    for m in entrainement.messages_wallets(j, ev, cfg, journal):
                        send(m)
                        time.sleep(1)
                    m = entrainement.message_methodes(j, cfg)
                    if m:
                        send(m)
                elif cfg.get("methodes_telegram"):   # dans le résumé de l'heure
                    for ligne, genre in entrainement.lignes_wallets(j, ev, cfg):
                        wallets.noter(ligne, genre)
            except Exception as e:
                print(f"entrainement {j['symbol']} : {type(e).__name__} {e}")
    sorties(journal, now, cfg, res)
    for j in actifs:
        p, age = prix.get(j["addr"], 0.0), now - j["t0"]
        j["pmax"] = max(j.get("pmax", j["p0"]), p)
        if not j.get("publie") and j["addr"] in prix:
            j["p_actuel"] = p   # tokens bloques : on garde leur prix pour verifier si le blocage etait juste
        for cle, sec in (("p1h", 3600), ("p6h", 6 * 3600), ("p24h", SUIVI)):
            if j.get(cle) is None and age >= sec:
                j[cle] = p
        if j.get("p24h") is not None:
            j["fini"] = True

def x(j, cle):
    return j[cle] / j["p0"] if j.get(cle) is not None and j["p0"] else None

def fx(j, cle):
    v = x(j, cle)
    return "?" if v is None else f"x{v:.2f}"

def bilan(journal, depuis):
    """Texte du bilan des alertes dont le suivi de 24 h est termine depuis `depuis`."""
    e = html.escape
    lots = [j for j in journal if j.get("fini") and j["t0"] + SUIVI >= depuis]
    pub = [j for j in lots if j["publie"]]
    blo = [j for j in lots if not j["publie"]]
    out = ["📊 <b>BILAN DES ALERTES</b> (suivi de 24 h terminé)"]
    if not lots:
        out.append("Aucune alerte terminée sur la période.")
        return "\n".join(out)
    if pub:
        x24 = [x(j, "p24h") for j in pub]
        xmax = [x(j, "pmax") for j in pub]
        out.append(f"\n<b>Publiées : {len(pub)}</b>")
        out.append(f"• Ont touché x2 au moins une fois : {sum(v >= 2 for v in xmax)}/{len(pub)}")
        out.append(f"• En gain après 24 h : {sum(v > 1 for v in x24)}/{len(pub)}")
        out.append(f"• Résultat médian à 24 h : x{statistics.median(x24):.2f}")
        out.append(f"• Mortes (−90 % ou pire) : {sum(v <= 0.1 for v in x24)}/{len(pub)}")
        # Strategie conseillee : mise egale, on encaisse la mise a x2, le reste suit le prix a 24 h
        strat = [(1 + 0.5 * x(j, "p24h")) if x(j, "pmax") >= 2 else x(j, "p24h") for j in pub]
        out.append(f"• Stratégie « mise récupérée à x2 », 10 € par alerte : "
                   f"{10 * len(pub)} € misés → {10 * sum(strat):.0f} €")
        meilleur = max(pub, key=lambda j: x(j, "pmax"))
        out.append(f"• Meilleure : {e(meilleur['symbol'])} (plus haut x{x(meilleur, 'pmax'):.1f})")
        out.append("\n" + "\n".join(f"{rond(j['tag'])} {e(j['symbol'])} : 1 h {fx(j,'p1h')} · 6 h {fx(j,'p6h')} · "
                                    f"24 h {fx(j,'p24h')} · max {fx(j,'pmax')}" for j in pub[:15]))
    if blo:
        x24b = [x(j, "p24h") for j in blo]
        out.append(f"\n<b>Bloquées par la sécurité : {len(blo)}</b> — médiane à 24 h x{statistics.median(x24b):.2f}, "
                   f"{sum(v <= 0.1 for v in x24b)} mortes")
    out.append("\n<i>Ce sont des chiffres passés, pas une promesse. Il faut plusieurs semaines pour qu'ils veuillent dire quelque chose.</i>")
    return "\n".join(out)

def main():
    if "--chats" in sys.argv:
        seen = {}
        for u in tg("getUpdates").get("result", []):
            for k in ("message", "my_chat_member", "channel_post", "chat_member"):
                c = (u.get(k) or {}).get("chat")
                if c:
                    seen[c["id"]] = f"{c.get('type')} : {c.get('title') or c.get('username') or c.get('first_name')}"
        for cid, name in seen.items():
            print(cid, name)
        return
    if "--maj" in sys.argv:   # lance par l'installation automatique : annonce la mise a jour dans le groupe
        if not reglages.lire().get("maj_message", True):
            return
        nouveau = [l.strip() for l in os.environ.get("MAJ_LISTE", "").splitlines() if l.strip()]
        nouveau = [l for l in nouveau if not l.lower().startswith(("merge", "wip"))][:8]
        if nouveau:
            send("🆕 <b>Mise à jour du robot installée</b>\n\n" + "\n".join("• " + html.escape(l) for l in nouveau)
                 + "\n\n<i>Le robot continue de tourner normalement. Détails : /aide · /regles</i>")
        return
    if "--test" in sys.argv:
        send("✅ Le robot des pépites est bien branché sur ce groupe. Il publiera ici les tokens qui passent la grille et la sécurité rugcheck, puis un bilan chaque soir.")
        return
    journal = lire(JOURNAL, [])
    if "--bilan" in sys.argv:
        print(bilan(journal, 0))
        return

    now = time.time()
    cfg = reglages.lire()
    etat = lire(ETAT, {"vus": {}, "dernier_bilan": ""})
    vus = {k: v for k, v in etat["vus"].items() if now - v < OUBLI_APRES}
    passage = {"t": now, "examines": 0, "candidats": 0, "publies": 0, "bloques": 0, "erreur": None, "pause": not cfg["actif"]}

    try:
        tous = scanner.scan(cfg)
    except Exception as e:
        tous = None
        passage["erreur"] = f"DexScreener : {type(e).__name__} {e}"[:300]
    if tous is not None:
        passage["examines"] = len(tous)
        rows = [t for t in tous if t["tag"]]
        passage["candidats"] = len(rows)
        if cfg["actif"]:
            for t in rows:
                cle = t["addr"] + "|" + t["tag"]   # un token annonce "TOT" peut revenir une fois "LANCE"
                if cle in vus:
                    t["deja"] = True
                    continue
                tot = t["tag"] == "TOT (<100k)" and cfg.get("tot_top10_max", 0) > cfg["sec_top10_max"]
                cfg_sec = dict(cfg, sec_top10_max=cfg["tot_top10_max"]) if tot else cfg   # tôt : gros détenteurs tolérés, avec avertissement
                sec = securite.verifier(t["addr"], cfg_sec) if cfg["sec_actif"] else {"ok": True, "bloque": [], "alertes": ["contrôle de sécurité désactivé"], "infos": {}}
                t["securite"] = sec
                if sec.get("pas_pret") and cfg.get("sec_secours"):
                    rc = etat.setdefault("rc_attente", {})
                    debut = rc.setdefault(t["addr"], now)
                    if now - debut >= cfg["sec_attente_min"] * 60:
                        sec = securite.verifier_secours(t, cfg_sec)
                        t["securite"] = sec
                        if not sec.get("pas_pret"):
                            passage["secours"] = passage.get("secours", 0) + 1
                            print(f"SECOURS {t['symbol']} : contrôle GeckoTerminal ({'ok' if sec['ok'] else '; '.join(sec['bloque'])})")
                if sec.get("pas_pret"):
                    t["attente"] = True
                    t.setdefault("raisons", []).append("Rugcheck n'a pas encore analysé ce token : re-vérifié au prochain passage")
                    passage["attente"] = passage.get("attente", 0) + 1
                    passage["rugcheck_pas_pret"] = passage.get("rugcheck_pas_pret", 0) + 1
                    print(f"ATTENTE {t['symbol']} : Rugcheck pas encore pret")
                    continue   # pas note comme vu : re-verifie au prochain passage
                top10 = (sec.get("infos") or {}).get("top10")
                if tot and sec["ok"] is not False and isinstance(top10, (int, float)) and top10 > cfg["sec_top10_max"]:
                    t["risque"] = top10
                if sec["ok"] is not False and cfg.get("copie_bloquer"):
                    try:
                        copie = scanner.original(t, journal, now, cfg)
                    except Exception as e:
                        copie = None
                        print(f"copie {t['symbol']} : {type(e).__name__} {e}")
                    if copie:
                        sec = dict(sec, ok=False, bloque=list(sec.get("bloque") or []) + [copie])
                        t["securite"] = sec
                if sec["ok"] is not False and cfg["det_actif"]:
                    n = (sec.get("infos") or {}).get("detenteurs")
                    if not n and not cfg["sec_actif"]:
                        n = (securite.verifier(t["addr"], cfg).get("infos") or {}).get("detenteurs")
                    if isinstance(n, int) and n > 0:
                        rythme, expl = engouement.mesurer(t["addr"], n, t["age_h"], now)
                        t["det_rythme"] = None if rythme is None else round(rythme)
                        t["det_expl"] = expl
                        if rythme is None or rythme < cfg["det_par_heure_min"]:
                            t["attente"] = True
                            t.setdefault("raisons", []).append(expl if rythme is None else
                                f"pas assez d'engouement : +{rythme:.0f} détenteurs/h ({expl}), minimum {cfg['det_par_heure_min']}")
                            passage["attente"] = passage.get("attente", 0) + 1
                            print(f"ATTENTE {t['symbol']} : {expl}")
                            continue   # pas publie, pas note comme vu : re-mesure au prochain passage
                    else:
                        sec["alertes"] = sec["alertes"] + ["nombre de détenteurs inconnu : engouement non mesuré"]
                if sec["ok"] is False:
                    passage["bloques"] += 1
                    print(f"BLOQUE {t['symbol']} : {'; '.join(sec['bloque'])}")
                else:
                    try:
                        r = send(fmt(t, sec), boutons=boutons_achat(t["addr"], cfg))
                    except urllib.error.HTTPError:
                        r = send(fmt(t, sec))   # si le bouton est refuse, l'alerte part quand meme
                    t["msg"] = ((r or {}).get("result") or {}).get("message_id")
                    passage["publies"] += 1
                    time.sleep(1)
                    if cfg["ana_actif"]:
                        try:
                            ana = analyse.analyser(t["addr"], sec, t.get("det_rythme"), TOKEN)
                            t["analyse"] = ana
                            send(analyse.telegram(ana), t["msg"])
                            time.sleep(1)
                        except Exception as e:
                            print(f"analyse {t['symbol']} : {type(e).__name__} {e}")
                if sec["ok"] is not False and cfg.get("achat_actif"):
                    demande_achat(t, now)
                vus[cle] = now
                journal.append({"addr": t["addr"], "symbol": t["symbol"], "tag": t["tag"], "t0": now, "p0": t["price"],
                                "mc0": t["mc"], "url": t["url"], "publie": sec["ok"] is not False, "bloque": sec["bloque"],
                                "alertes": sec["alertes"], "infos": sec["infos"], "det_rythme": t.get("det_rythme"), "analyse": t.get("analyse"), "pmax": t["price"],
                                "liq0": t["liq"], "msg": t.get("msg"), "risque": t.get("risque"), "note": t.get("note"),
                                "p1h": None, "p6h": None, "p24h": None,
                                # tout ce que le robot voyait au moment de l'alerte, pour trouver plus tard les signes des bons tokens
                                "signes": {k: t.get(k) for k in ("age_h", "liq", "vol", "vh1", "b", "s", "h1b", "h1s", "h1p", "h24p", "socials", "site")}})
        try:
            import precoce
            precoce.passage(tous, journal, now, cfg, marches)
        except Exception as e:
            print(f"precoce : {type(e).__name__} {e}")
        try:
            import escaliers
            escaliers.passage(journal, now, cfg)
        except Exception as e:
            print(f"escaliers : {type(e).__name__} {e}")
        try:
            import selection
            selection.passage(tous, journal, now, cfg, marches)
        except Exception as e:
            print(f"selection : {type(e).__name__} {e}")
        try:   # 🌡️ météo du marché (toutes les 5 min, ne touche à rien d'autre)
            import meteo
            meteo.passage(tous, now)
        except Exception as e:
            print(f"meteo : {type(e).__name__} {e}")
        # Derniere analyse complete, pour le tableau de bord
        ecrire(ANALYSE, {"t": now, "tokens": tous})
    journal = [j for j in journal if j["p0"]]   # sans prix de depart, pas de mesure possible

    try:
        suivre(journal, now, cfg)
    except Exception as e:
        passage["erreur"] = (passage["erreur"] or "") + f" suivi des prix : {type(e).__name__}"
    if cfg["actif"]:
        try:
            tableau(journal, now, cfg, etat)
        except Exception as e:
            passage["erreur"] = (passage["erreur"] or "") + f" tableau épinglé : {type(e).__name__}"

    if cfg["actif"]:   # résumé des tests (7 méthodes, ⏩, radar, guetteurs) : un message par heure
        try:
            if cfg.get("tg_resume_actif", True):
                wallets.envoyer_si_l_heure(send, cfg, journal)
        except Exception as e:
            print(f"resume tests : {type(e).__name__} {e}")

    # Bilan du jour, une fois, apres l'heure choisie (heure de Paris)
    ici = datetime.now(PARIS)
    jour = ici.strftime("%Y-%m-%d")
    if cfg["actif"] and ici.hour >= cfg["bilan_heure"] and etat.get("dernier_bilan") != jour:
        send(bilan(journal, now - 24 * 3600))
        if cfg.get("entr_actif"):
            try:
                send(entrainement.telegram(journal, cfg, now))
            except Exception as e:
                print(f"entrainement : {type(e).__name__} {e}")
        etat["dernier_bilan"] = jour

    etat["vus"] = vus
    etat["rc_attente"] = {a: d for a, d in (etat.get("rc_attente") or {}).items() if now - d < 3600}
    ecrire(JOURNAL, journal)
    ecrire(ETAT, etat)
    passages = lire(PASSAGES, [])[-2999:] + [passage]
    ecrire(PASSAGES, passages)
    print(f"{passage['examines']} examine(s), {passage['candidats']} candidat(s), {passage['publies']} publie(s), "
          f"{passage['bloques']} bloque(s), {passage.get('attente', 0)} en attente, {sum(1 for j in journal if not j.get('fini'))} en suivi"
          + (" [PAUSE]" if passage["pause"] else "") + (f" ERREUR {passage['erreur']}" if passage["erreur"] else ""))
    if passage["erreur"]:
        sys.exit(1)

if __name__ == "__main__":
    main()
