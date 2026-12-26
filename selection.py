#!/usr/bin/env python3
"""🎯 Wallet fictif « Sélection 50 € » : avec beaucoup plus de tokens (radar, PumpPortal), on ne mise que sur
les mieux notés (⭐ note >= sel_note_min). 0,1 SOL par token, 5 en cours au maximum, capital ≈ 50 €.
Revente avec la méthode 3️⃣ (la meilleure sur 21 achats) : moitié à ×2, revente à ×1 si ça retombe après ×1,5,
stop −50 %, rug. Aucun argent réel. Appelé par bot.py a chaque passage."""
import copy, html, json, os, time, urllib.request
import reglages, entrainement

FICHIER = os.path.join(reglages.DIR, "selection.json")
METHODE = "x1_15"     # 3️⃣
X16 = 1.6   # 🧪 wallet test : memes achats que le TOP, tout revendu a x1,6
TETE = "🎯 <b>TOP ⭐ · MEILLEURES NOTES</b> (fictif)"
_SOL = {"t": 0, "eur": None}

def lire():
    try:
        with open(FICHIER) as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (FileNotFoundError, ValueError):
        return {}

def ecrire(d):
    with open(FICHIER + ".tmp", "w") as f:
        json.dump(d, f, ensure_ascii=False)
    os.replace(FICHIER + ".tmp", FICHIER)

def sol_eur():
    """Prix du SOL en euros (DexScreener : SOL/USDC et EURC/USDC), garde 10 min."""
    if time.time() - _SOL["t"] < 600:
        return _SOL["eur"]
    _SOL["t"] = time.time()
    try:
        import scanner
        def px(addr):
            ps = [p for p in scanner.get("/tokens/v1/solana/" + addr)
                  if (p.get("baseToken") or {}).get("address") == addr and (p.get("quoteToken") or {}).get("symbol") == "USDC"]
            ps.sort(key=lambda p: -((p.get("liquidity") or {}).get("usd") or 0))
            return float(ps[0]["priceUsd"]) if ps else None
        usd, eurc = px("So11111111111111111111111111111111111111112"), px("HzwqbKZw8HxMN6bF2yFZNrht3c2iXXzpKcFu7uBEDKtr")
        _SOL["eur"] = usd / eurc if usd and eurc else None
    except Exception:
        pass
    return _SOL["eur"]

def sol(v, signe=False):
    t = f"{abs(v):.3f}".replace(".", ",") + " SOL"
    eur = sol_eur()
    if eur:
        t += f" (≈{abs(v) * eur:.2f} €)".replace(".", ",")
    return (("+" if v >= 0 else "−") if signe else ("−" if v < 0 else "")) + t

def resultat(p, c):
    """Resultat en SOL d'une position (valeur actuelle si encore ouverte), frais compris."""
    st = (p["j"].get("strat") or {}).get(METHODE)
    if not st:
        return 0.0
    pct, fixe = c["entr_frais_pct"] / 100, c["entr_frais_fixe"]
    q = max(st["mise"] - fixe, 0) * (1 - pct)
    val = st["recu"] + (max(q * st["reste"] * st.get("x", 1) * (1 - pct) - fixe, 0) if not st["ferme"] else 0)
    return (val / st["mise"] - 1) * p["mise"]

def ouverte(p):
    st = (p["j"].get("strat") or {}).get(METHODE) or {}
    return not st.get("ferme") and not st.get("exclu")

def bilan(d, c, cle="positions"):
    pos = d.get(cle) or []
    fermees = [p for p in pos if not ouverte(p)]
    res_f = sum(resultat(p, c) for p in fermees)
    en_cours = sum(resultat(p, c) for p in pos if ouverte(p))
    gagnes = [resultat(p, c) for p in fermees if resultat(p, c) > 0]
    perdus = [resultat(p, c) for p in fermees if resultat(p, c) <= 0]
    cap = d.get("capital_sol") or c["sel_capital_eur"] / (sol_eur() or 54)
    return {"capital": round(cap, 6), "solde": round(cap + res_f + en_cours, 6), "resultat": round(res_f, 6),
            "en_cours": round(en_cours, 6), "ouverts": sum(1 for p in pos if ouverte(p)), "n": len(pos),
            "gagnants": len(gagnes), "perdants": len(perdus), "gains": round(sum(gagnes), 6), "pertes": round(sum(perdus), 6)}

def securite_ok(t, d, now, c):
    """True / False, ou None si on ne sait pas encore (Rugcheck pas pret : re-essai au passage suivant)."""
    sec = t.get("securite")
    if sec is not None and not sec.get("pas_pret"):
        return sec.get("ok") is not False
    import securite
    cache = d.setdefault("sec", {})
    deja = cache.get(t["addr"])
    if deja and now - deja["t"] < 3600 and deja["ok"] is not None:
        return deja["ok"]
    r = securite.verifier(t["addr"], c)
    if r.get("pas_pret"):
        debut = (deja or {}).get("debut", now)
        cache[t["addr"]] = {"t": now, "ok": None, "debut": debut}
        if c.get("sec_secours") and now - debut >= c["sec_attente_min"] * 60:
            r = securite.verifier_secours(t, c)
        if r.get("pas_pret"):
            return None
    ok = r.get("ok") is not False
    cache[t["addr"]] = {"t": now, "ok": ok, "pourquoi": (r.get("bloque") or [])[:2], "infos": r.get("infos"),
                        "lp_libre": any("LP Unlocked" in str(x) or "LP non verrouill" in str(x) for x in (r.get("bloque") or []) + (r.get("alertes") or []))}
    return ok

def envoyer_ar(texte):
    envoyer(texte, "antirug")

def envoyer(texte, genre="sel"):
    """genre « sel » = messages du 🎯 TOP, « antirug » = messages anti-rug : chacun a son interrupteur (tri du 20/12)."""
    if not reglages.lire().get("antirug_telegram" if genre == "antirug" else "sel_telegram"):
        return
    import bot
    try:
        bot.send(texte)
        time.sleep(1)
    except Exception as e:
        print(f"telegram selection : {type(e).__name__}")

def demande_robot(t, now, esc_x=None, escalier=False, regle=None, strat=None, robot_n=None):
    """Depose une demande pour le robot d'achat (service pepites-achat), marquee « top »
    (ou « labo » quand le robot suit une strategie du labo : sa revente est dans « regle »)."""
    d = os.path.join(reglages.DIR, "achats", "demandes")
    if not os.path.isdir(d):
        return
    try:
        f = os.path.join(d, (f"r{robot_n}_{int(now)}_{t['addr']}.json" if robot_n else f"{int(now)}_top_{t['addr']}.json"))   # 🤖2 🤖3 robots 2 et 3 (simulation seulement)
        with open(f + ".tmp", "w") as fh:
            json.dump({"addr": t["addr"], "symbol": t["symbol"], "tag": t.get("tag") or t.get("tag_test"), "t": now,
                       "url": t.get("url"), "source": "labo" if regle else "top", "note": t.get("note"), "prix": t.get("price"), "esc_x": esc_x, "escalier": bool(escalier),
                       "regle": regle, "strat": strat}, fh)
        os.replace(f + ".tmp", f)
    except OSError as e:
        print(f"demande robot {t['symbol']} : {e}")

def signal_vente_robot(p, part, raison, now, robot_n):
    """🤖 La stratégie suivie vient de vendre (part = fraction du reste) : le robot n vend pareil, au même moment (26/12, Laurent :
    « il faut que le robot suive exactement la stratégie »). Fichier s{n}_<heure>_<adresse>.json lu par pepites-achat."""
    d = os.path.join(reglages.DIR, "achats", "demandes")
    if not os.path.isdir(d):
        return
    try:
        f = os.path.join(d, f"s{robot_n}_{int(now * 1000)}_{p['addr']}.json")
        with open(f + ".tmp", "w") as fh:
            json.dump({"addr": p["addr"], "symbol": p.get("symbol"), "t": now, "part": part, "raison": raison}, fh)
        os.replace(f + ".tmp", f)
    except OSError as e:
        print(f"signal vente robot {p.get('symbol')} : {e}")

# ---------- 🛡 Anti-rug : le TOP n'achete pas un token dangereux ; on le suit « pour du faux » pour verifier ----------
# ---------- 🪜 Tokens « escalier » : montee lente et reguliere poussee par un robot (milliers de micro-transactions) ----------
ESC_1812 = {"hVV7L9hewWBgE8zPvxhkUN6ZKfbhZdn6AaeDrLVpump", "82VtFjY5mkDtG4PKoUDQEzSHXneuFPYEY2hczbtspump",
            "2diUFer1p7XL3cTNsjtD4Cg7Awn7vMWpzTTF2TFppump", "C7bUWnaT3J8CUuvcoNZk9wi4c9uX2Nojob5gQoPzpump"}   # TENEO, XPAY, VAR, FOLIO

def escalier(t, c):
    tx = (t.get("b") or 0) + (t.get("s") or 0)
    return bool(c.get("esc_actif") and tx >= c["esc_tx_min"] and (t.get("vol") or 0) / max(tx, 1) < c["esc_tx_usd_max"]
                and (t.get("age_h") or 0) * 60 >= c["esc_age_min"])

def antirug_raisons(sec, liq, c, age_min=None):
    """Raisons (texte) et detecteurs declenches pour ce token."""
    s = sec or {}
    ini, raisons, quoi = s.get("inities"), [], []
    if age_min is not None and age_min < c["antirug_age_min"]:
        raisons.append(f"⏱ Arrivé sur PumpSwap il y a <b>{age_min:.0f} min</b> seulement : trop tôt. "
                       "Le 18/12, 11 achats sur 18 faits aussi tôt ont fini en rug.")
        quoi.append("jeune")
    if ini is not None and ini >= c["antirug_seuil"]:
        raisons.append(f"👥 Insiders : <b>{ini:.0f} %</b> du token, dans {s.get('reseaux') or '?'} groupe(s) de wallets liés : "
                       "ils peuvent tout revendre d'un coup.")
        quoi.append("insiders")
    if 0 < (liq or 0) < c["antirug_liq"]:
        raisons.append(f"💧 Liquidité : <b>{liq:,.0f} $</b>".replace(",", " ") + " seulement : le token vient d'arriver sur PumpSwap "
                       "et n'a pas encore monté. Sur 21 tokens comme ça, 9 sur 10 se sont effondrés.")
        quoi.append("liquidite")
    return raisons, quoi

def antirug_achat(p, c):
    """Anti-rug coupe (test) : le TOP achete quand meme, on previent."""
    raisons, quoi = antirug_raisons(p.get("sec"), (p.get("j") or {}).get("liq0"), c)
    if not raisons:
        return
    p["antirug"], p["antirug_quoi"] = True, quoi
    envoyer_ar(f"🛡 <b>ANTI-RUG (test)</b> · ⚠️ <b>{html.escape(p['symbol'])}</b>\n" + "\n".join(raisons)
            + "\n🧪 Le TOP l'achète quand même : on regarde si l'alerte avait raison.")

def antirug_fin(p, r, d):
    """Verdict quand un token signale (achete ou evite) est termine, et score de chaque detecteur."""
    if not p.get("antirug") or p.get("antirug_fin"):
        return
    p["antirug_fin"] = True
    sc = d.setdefault("antirug", {"raison": 0, "tort": 0, "evite": 0.0, "rate": 0.0})
    for k in [sc] + [sc.setdefault("par", {}).setdefault(q, {"raison": 0, "tort": 0, "evite": 0.0, "rate": 0.0})
                     for q in p.get("antirug_quoi") or []]:
        if r < 0:
            k["raison"] += 1; k["evite"] += -r
        else:
            k["tort"] += 1; k["rate"] += r
    if p.get("fantome"):
        v = (f"✅ <b>Bien évité</b> : il aurait fait perdre {sol(-r)}." if r < 0
             else f"❌ <b>Raté</b> : il aurait rapporté {sol(r)}.")
    else:
        v = (f"✅ <b>L'alerte avait raison</b> : perte de {sol(-r)}." if r < 0
             else f"❌ <b>L'alerte s'est trompée</b> : gain de {sol(r)}.")
    envoyer_ar(f"🛡 <b>ANTI-RUG</b> · {html.escape(p['symbol'])} est terminé\n{v}\n\n"
            f"📊 Score : ✅ {sc['raison']} bonne(s) décision(s) · ❌ {sc['tort']} erreur(s)\n"
            f"Ce que l'anti-rug rapporte au TOP : <b>{sol(sc['evite'] - sc['rate'], True)}</b>")

def du_radar(t):
    return not t.get("tag") and t.get("src_test") == "radar"

def acheter_sans_radar(tous, d, now, c, vus):
    """🧪 Wallet test « TOP sans radar » : memes regles que le TOP (note, 15 min, securite, anti-rug, escaliers, revente),
    mais jamais un token trouve par le radar. Ses propres places (sel_max) et son propre argent fictif. Pas de Telegram."""
    sr = d.setdefault("srad", [])
    deja = {p["addr"] for p in sr if now - p["t"] < 3 * 86400}
    cands = sorted((t for t in tous or [] if (t.get("tag") or t.get("precoce")) and not t.get("attente") and not du_radar(t)
                    and (t.get("note") or 0) >= c["sel_note_min"] and t.get("price") and t["addr"] not in deja
                    and not t.get("deja") and now - vus.get(t["addr"], now) < 900), key=lambda t: -t["note"])
    for t in cands:
        if sum(1 for p in sr if ouverte(p)) >= c["sel_max"]:
            break
        b = bilan(d, c, "srad")
        if b["capital"] + b["resultat"] - sum(p["mise"] for p in sr if ouverte(p)) < c["sel_mise"]:
            break
        if not securite_ok(t, d, now, c):
            continue
        sec_inf = (t.get("securite") or {}).get("infos") or (d.get("sec") or {}).get(t["addr"], {}).get("infos")
        esc = escalier(t, c)
        raisons, _ = ([], []) if esc else antirug_raisons(sec_inf, t.get("liq") or 0, c, (t.get("age_h") or 0) * 60)
        if raisons and c.get("antirug_actif"):
            continue
        j = {"publie": True, "symbol": t["symbol"], "tag": t.get("tag") or t.get("tag_test"), "addr": t["addr"],
             "t0": now, "p0": t["price"], "liq0": t.get("liq") or 0}
        obj = c["esc_x"] if esc else (c.get("top_x") or None)
        j["regle"] = {"tout": obj} if obj else {}
        entrainement.avancer(j, t["price"], t.get("liq") or 0, now, c, cles=[METHODE])
        sr.append({"addr": t["addr"], "symbol": t["symbol"], "t": now, "mise": c["sel_mise"], "note": t["note"],
                   "source": "vraie alerte" if t.get("tag") else {"nouv": "nouvelle source 🆕"}.get(t.get("src_test"), "entrée plus tôt ⏩"),
                   "url": t.get("url"), "j": j, "escalier": esc})

def passage(tous, journal, now, c, marches):
    if not c.get("sel_actif") or not c.get("actif"):
        return
    import bot, scanner
    d = lire()
    d["sec"] = {a: v for a, v in (d.get("sec") or {}).items() if now - v["t"] < 6 * 3600}
    pos = d.setdefault("positions", [])
    if not d.get("capital_sol") and sol_eur():   # 50 € convertis en SOL une fois pour toutes (au cours du jour)
        d["capital_sol"] = round(c["sel_capital_eur"] / sol_eur(), 4)
    # ⏱ refusé seulement parce que « trop jeune » : on le revérifie pendant 15 min (il peut devenir achetable)
    jeunes = {p["addr"] for p in d.get("fantomes") or [] if p.get("antirug_quoi") == ["jeune"]
              and now - p["t"] < 900 and not p.get("rattrape")}
    deja = {p["addr"] for p in pos + (d.get("fantomes") or []) if now - p["t"] < 3 * 86400} - jeunes
    # on n'achete qu'un token tout frais : vu pour la premiere fois il y a moins de 15 min (sinon on arrive trop tard)
    vus = {a: t0 for a, t0 in (d.get("vus") or {}).items() if now - t0 < 86400}
    for t in tous or []:
        if t.get("tag") or t.get("precoce"):
            vus.setdefault(t["addr"], now)
    d["vus"] = vus
    # 1) achats : tokens qui seraient alertes (vraie alerte ou test) et bien notes, du mieux note au moins bien
    candidats = sorted((t for t in tous or [] if (t.get("tag") or t.get("precoce")) and not t.get("attente")
                        and (t.get("note") or 0) >= c["sel_note_min"] and t.get("price") and t["addr"] not in deja
                        and not t.get("deja") and now - vus.get(t["addr"], now) < 900),
                       key=lambda t: -t["note"])
    for t in candidats:
        if sum(1 for p in pos if ouverte(p)) >= c["sel_max"]:
            break
        b = bilan(d, c)
        if b["capital"] + b["resultat"] - sum(p["mise"] for p in pos if ouverte(p)) < c["sel_mise"]:
            break   # plus assez d'argent fictif libre
        ok = securite_ok(t, d, now, c)
        if not ok:
            continue
        sec_inf = (t.get("securite") or {}).get("infos") or (d.get("sec") or {}).get(t["addr"], {}).get("infos")
        esc = escalier(t, c)
        raisons, quoi = ([], []) if esc else antirug_raisons(sec_inf, t.get("liq") or 0, c, (t.get("age_h") or 0) * 60)
        if raisons and c.get("antirug_actif") and t["addr"] in jeunes:
            continue   # toujours refusé : déjà signalé, on réessaie au passage suivant (sans nouveau message)
        if raisons and c.get("antirug_actif"):
            # 🛡 on n'achete pas ; on le suit pour du faux, pour savoir si on a bien fait
            jf = {"publie": True, "symbol": t["symbol"], "tag": t.get("tag") or t.get("tag_test"), "addr": t["addr"],
                  "t0": now, "p0": t["price"], "liq0": t.get("liq") or 0}
            entrainement.avancer(jf, t["price"], t.get("liq") or 0, now, c, cles=[METHODE])
            d.setdefault("fantomes", []).append({"addr": t["addr"], "symbol": t["symbol"], "t": now, "mise": c["sel_mise"],
                                                 "note": t["note"], "url": t.get("url"), "j": jf, "sec": sec_inf,
                                                 "fantome": True, "antirug": True, "antirug_quoi": quoi})
            deja.add(t["addr"])
            envoyer_ar(f"🛡 <b>ANTI-RUG</b> · ⛔ <b>{html.escape(t['symbol'])}</b> pas acheté   ⭐ {t['note']}/100\n" + "\n".join(raisons)
                    + f"\n👀 Je le suis quand même pour du faux, pour vérifier qu'on a eu raison.\n<code>{html.escape(t['addr'])}</code>")
            continue
        if t["addr"] in jeunes:   # il a passé l'âge minimum et tout est OK : on l'achète
            for f in d.get("fantomes") or []:
                if f["addr"] == t["addr"]:
                    f["rattrape"] = now
            envoyer_ar(f"⏱ <b>{html.escape(t['symbol'])}</b> refusé « trop jeune » tout à l'heure : il a maintenant passé "
                    f"{c['antirug_age_min']:g} min et tout est OK, on l'achète.")
        j = {"publie": True, "symbol": t["symbol"], "tag": t.get("tag") or t.get("tag_test"), "addr": t["addr"],
             "t0": now, "p0": t["price"], "liq0": t.get("liq") or 0}
        obj = c["esc_x"] if esc else (c.get("top_x") or None)
        if obj:
            j["regle"] = {"tout": obj}   # 🎯 on revend tout a x1,6 (🪜 escalier : esc_x), on n'attend pas x2
        entrainement.avancer(j, t["price"], t.get("liq") or 0, now, c, cles=[METHODE])
        p = {"addr": t["addr"], "symbol": t["symbol"], "t": now, "mise": c["sel_mise"], "note": t["note"],
             "source": "vraie alerte" if t.get("tag") else {"radar": "radar 📡", "nouv": "nouvelle source 🆕"}.get(t.get("src_test"), "entrée plus tôt ⏩"),
             "url": t.get("url"), "j": j, "escalier": esc,
             # observation anti-rug : la fiche Rugcheck au moment de l'achat (rien n'est decide avec, pour l'instant)
             "sec": ((t.get("securite") or {}).get("infos") or (d.get("sec") or {}).get(t["addr"], {}).get("infos"))}
        pos.append(p)
        jx = copy.deepcopy(j)
        jx["regle"] = {} if c.get("top_x") else {"tout": X16}   # 🧪 copie avec l'autre regle : ancienne (si le TOP est a x1,6) ou x1,6
        d.setdefault("x16", []).append(dict(p, j=jx, sec=None))
        if c.get("moitie_x"):   # 🧪 test « moitié tôt » (19/12) : mêmes achats, la moitié revendue à ×1,3, le reste comme le TOP
            jm = copy.deepcopy(j)
            jm["regle"] = dict(jm.get("regle") or {}, moitie=c["moitie_x"])
            d.setdefault("m13", []).append(dict(p, j=jm, sec=None))
        deja.add(t["addr"])
        import labo
        if not labo.robot_strat():   # 🤖 le robot suit une stratégie du labo : il ne copie plus le TOP
            demande_robot(t, now, obj, esc)   # le robot d'achat suit ce wallet si « achat_top » est coché
        b = bilan(d, c)
        envoyer(f"{TETE}\n🛒 <b>ACHAT</b> — {sol(c['sel_mise'])}\n💎 <b>{html.escape(t['symbol'])}</b> {bot.rond(j['tag'])}   ⭐ <b>{t['note']}/100</b>\n\n"
                f"💰 Vaut <b>{scanner.fmt_usd(t['mc'])}</b> · créé il y a {bot.duree(t['age_h'])}\n"
                f"📈 {bot.pc(t.get('h1p'))} sur 1 h · {bot.pc(t.get('h24p'))} sur 24 h\n"
                f"🔎 Trouvé par : {p['source']}\n"
                + (f"🪜 <b>Token escalier</b> (montée lente poussée par un robot) : revente de <b>tout à ×{str(c['esc_x']).replace('.', ',')}</b> · stop −50 %\n\n" if esc else
                   (f"🎯 Revente : <b>tout à ×{str(c['top_x']).replace('.', ',')}</b> · revend à ×1 si ça retombe après ×1,5 · stop −50 %\n\n" if c.get("top_x") else
                    f"🎯 Revente : moitié à ×2, le reste s'il recule de {c['top_recul']:g} % · revend à ×1 si ça retombe après ×1,5 · stop −50 %\n\n")) +
                f"💼 Solde {sol(b['solde'])} · {b['ouverts']}/{c['sel_max']} achats en cours\n"
                f"📊 <a href=\"{html.escape(t.get('url') or '')}\">DexScreener</a>\n<code>{html.escape(t['addr'])}</code>")
        if not esc:
            antirug_achat(p, c)
    # acheter_sans_radar(tous, d, now, c, vus)   # 🧪 « TOP sans radar » retiré (demande du 20/12 : en déficit, ne sert plus)
    try:   # 🧪 labo : chaque stratégie avec ses propres réglages (fictif, ne touche à rien d'autre)
        import labo
        labo.passage(tous, d, now, c, vus, marches, journal)
    except Exception as e:
        print(f"labo : {type(e).__name__} {e}")
    if not d.get("_esc1812"):   # une seule fois : les 4 escaliers deja achetes passent a « tout a x1,6 »
        for p in pos:
            if p["addr"] in ESC_1812 and ouverte(p):
                p["escalier"], p["j"]["regle"] = True, {"tout": c["esc_x"]}
        d["_esc1812"] = True
    if not d.get("_x16"):   # une seule fois : le wallet test x1,6 reprend les achats du TOP encore en cours sans vente
        for p in pos:
            st = (p["j"].get("strat") or {}).get(METHODE) or {}
            if ouverte(p) and not st.get("ventes") and p["addr"] not in {q["addr"] for q in d.get("x16") or []}:
                jx = copy.deepcopy(p["j"])
                jx["regle"] = {"tout": X16}
                d.setdefault("x16", []).append(dict(p, j=jx, sec=None))
        d["_x16"] = True
    if not d.get("_topx1912") and c.get("top_x"):   # une seule fois (19/12) : les achats en cours sans vente passent a « tout a x1,6 »,
        for p in pos + (d.get("srad") or []):      # et leur copie du wallet test reprend l'ancienne regle
            st = (p["j"].get("strat") or {}).get(METHODE) or {}
            if ouverte(p) and not st.get("ventes") and not p.get("escalier"):
                p["j"].setdefault("regle", {})["tout"] = c["top_x"]
        for p in d.get("x16") or []:
            st = (p["j"].get("strat") or {}).get(METHODE) or {}
            if ouverte(p) and not st.get("ventes") and not p.get("escalier"):
                p["j"]["regle"] = {}
        d["_topx1912"] = True
    for p in pos + (d.get("fantomes") or []) + (d.get("srad") or []) + (d.get("x16") or []) + (d.get("m13") or []):   # 🎯 apres x2, le reste part s'il recule de top_recul % depuis son plus haut
        if ouverte(p):
            p["j"].setdefault("regle", {})["recul"] = c["top_recul"] / 100
    # 2) suivi des positions ouvertes : ventes
    ouv = [p for p in pos if ouverte(p)]
    if ouv:
        try:
            res = marches({p["addr"] for p in ouv})
        except Exception:
            res = None
        if res is not None:
            for p in ouv:
                px, liq = res.get(p["addr"]) or (0.0, 0)
                ev = [e for e in entrainement.avancer(p["j"], px or 1e-30, liq, now, c, cles=[METHODE]) if e[1] == "vente"]
                if not ev:
                    continue
                st = p["j"]["strat"][METHODE]
                lignes = [f"{'tout' if part >= 1 else f'{part * 100:.0f} %'} à <b>{bot.xx(st['ventes'][-1][1])}</b> ({html.escape(entrainement.raison(pq))})"
                          for _, _, part, pq in ev]
                b = bilan(d, c)
                if st["ferme"]:
                    r = resultat(p, c)
                    antirug_fin(p, r, d)
                    fin = f"{'✅' if r >= 0 else '❌'} Résultat : <b>{sol(r, True)}</b>"
                    icone = "🟩" if r >= 0 else "🟥"
                else:
                    fin, icone = "<i>Le reste continue.</i>", "🟨"
                envoyer(f"{TETE}\n{icone} <b>VENTE</b> — 💎 <b>{html.escape(p['symbol'])}</b>   ⭐ {p['note']}/100\n"
                        + "\n".join(lignes) + f"\n{fin}\n\n💼 Solde {sol(b['solde'])} (parti de {sol(b['capital'])}) · "
                        f"✅ {b['gagnants']} · ❌ {b['perdants']} · ⏳ {b['ouverts']} en cours")
    # 3) tokens evites par l'anti-rug : on les suit pour du faux, verdict quand la methode aurait tout revendu
    fant = [p for p in d.get("fantomes") or [] if ouverte(p)]
    if fant:
        try:
            resf = marches({p["addr"] for p in fant})
        except Exception:
            resf = None
        if resf is not None:
            for p in fant:
                px, liq = resf.get(p["addr"]) or (0.0, 0)
                entrainement.avancer(p["j"], px or 1e-30, liq, now, c, cles=[METHODE])
                if not ouverte(p):
                    antirug_fin(p, resultat(p, c), d)
    # 4) 🧪 wallets test : x1,6 (memes achats que le TOP, tout revendu a x1,6) et TOP sans radar (meme revente que le TOP)
    x16 = [p for p in (d.get("x16") or []) + (d.get("srad") or []) + (d.get("m13") or []) if ouverte(p)]
    if x16:
        try:
            resx = marches({p["addr"] for p in x16})
        except Exception:
            resx = None
        if resx is not None:
            for p in x16:
                px, liq = resx.get(p["addr"]) or (0.0, 0)
                entrainement.avancer(p["j"], px or 1e-30, liq, now, c, cles=[METHODE])
    d["x16"] = [p for p in d.get("x16") or [] if ouverte(p) or now - p["t"] < 30 * 86400]
    d["srad"] = [p for p in d.get("srad") or [] if ouverte(p) or now - p["t"] < 30 * 86400]
    d["m13"] = [p for p in d.get("m13") or [] if ouverte(p) or now - p["t"] < 30 * 86400]
    d["fantomes"] = [p for p in d.get("fantomes") or [] if ouverte(p) or now - p["t"] < 7 * 86400]
    d["positions"] = [p for p in pos if ouverte(p) or now - p["t"] < 30 * 86400]
    d["bilan"] = bilan(d, c)
    ecrire(d)
