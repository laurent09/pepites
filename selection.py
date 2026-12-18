#!/usr/bin/env python3
"""🎯 Wallet fictif « Sélection 50 € » : avec beaucoup plus de tokens (radar, PumpPortal), on ne mise que sur
les mieux notés (⭐ note >= sel_note_min). 0,1 SOL par token, 5 en cours au maximum, capital ≈ 50 €.
Revente avec la méthode 3️⃣ (la meilleure sur 21 achats) : moitié à ×2, revente à ×1 si ça retombe après ×1,5,
stop −50 %, rug. Aucun argent réel. Appelé par bot.py a chaque passage."""
import html, json, os, time, urllib.request
import reglages, entrainement

FICHIER = os.path.join(reglages.DIR, "selection.json")
METHODE = "x1_15"     # 3️⃣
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

def bilan(d, c):
    pos = d.get("positions") or []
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
    cache[t["addr"]] = {"t": now, "ok": ok, "pourquoi": (r.get("bloque") or [])[:2], "infos": r.get("infos")}
    return ok

def envoyer(texte):
    import bot
    try:
        bot.send(texte)
        time.sleep(1)
    except Exception as e:
        print(f"telegram selection : {type(e).__name__}")

def demande_robot(t, now):
    """Depose une demande pour le robot d'achat (service pepites-achat), marquee « top »."""
    d = os.path.join(reglages.DIR, "achats", "demandes")
    if not os.path.isdir(d):
        return
    try:
        f = os.path.join(d, f"{int(now)}_top_{t['addr']}.json")
        with open(f + ".tmp", "w") as fh:
            json.dump({"addr": t["addr"], "symbol": t["symbol"], "tag": t.get("tag") or t.get("tag_test"), "t": now,
                       "url": t.get("url"), "source": "top", "note": t.get("note")}, fh)
        os.replace(f + ".tmp", f)
    except OSError as e:
        print(f"demande robot {t['symbol']} : {e}")

# ---------- 🛡 Anti-rug (test) : on previent, on n'empeche rien, et on compte qui avait raison ----------
def antirug_achat(p, c):
    s = p.get("sec") or {}
    ini, liq = s.get("inities"), (p.get("j") or {}).get("liq0") or 0
    raisons = []
    if ini is not None and ini >= c["antirug_seuil"]:
        raisons.append(f"👥 Insiders : <b>{ini:.0f} %</b> du token, dans {s.get('reseaux') or '?'} groupe(s) de wallets liés : "
                       "ils peuvent tout revendre d'un coup.")
        p.setdefault("antirug_quoi", []).append("insiders")
    if 0 < liq < c["antirug_liq"]:
        raisons.append(f"💧 Liquidité : <b>{liq:,.0f} $</b>".replace(",", " ") + " seulement : le token vient d'arriver sur PumpSwap "
                       "et n'a pas encore monté. Sur 21 tokens comme ça, 9 sur 10 se sont effondrés.")
        p.setdefault("antirug_quoi", []).append("liquidite")
    if not raisons:
        return
    p["antirug"] = True
    envoyer(f"🛡 <b>ANTI-RUG (test)</b> · ⚠️ <b>{html.escape(p['symbol'])}</b>\n" + "\n".join(raisons)
            + "\n🧪 Le TOP l'achète quand même : on regarde si l'alerte avait raison.")

def antirug_fin(p, r, d):
    if not p.get("antirug") or p.get("antirug_fin"):
        return
    p["antirug_fin"] = True
    sc = d.setdefault("antirug", {"raison": 0, "tort": 0, "evite": 0.0, "rate": 0.0})
    if r < 0:
        sc["raison"] += 1; sc["evite"] += -r
        v = f"✅ <b>Il avait raison</b> : perte de {sol(-r)} qu'on aurait évitée."
    else:
        sc["tort"] += 1; sc["rate"] += r
        v = f"❌ <b>Il s'est trompé</b> : gain de {sol(r)} qu'on aurait raté."
    for q in p.get("antirug_quoi") or []:   # score de chaque detecteur, pour le bilan
        k = sc.setdefault("par", {}).setdefault(q, {"raison": 0, "tort": 0, "evite": 0.0, "rate": 0.0})
        if r < 0:
            k["raison"] += 1; k["evite"] += -r
        else:
            k["tort"] += 1; k["rate"] += r
    bilan_ar = sc["evite"] - sc["rate"]
    envoyer(f"🛡 <b>ANTI-RUG (test)</b> · {html.escape(p['symbol'])} est terminé\n{v}\n\n"
            f"📊 Score : ✅ {sc['raison']} bonne(s) alerte(s) · ❌ {sc['tort']} erreur(s)\n"
            f"S'il avait été activé : <b>{sol(bilan_ar, True)}</b> pour le TOP.")

def passage(tous, journal, now, c, marches):
    if not c.get("sel_actif") or not c.get("actif"):
        return
    import bot, scanner
    d = lire()
    d["sec"] = {a: v for a, v in (d.get("sec") or {}).items() if now - v["t"] < 6 * 3600}
    pos = d.setdefault("positions", [])
    if not d.get("capital_sol") and sol_eur():   # 50 € convertis en SOL une fois pour toutes (au cours du jour)
        d["capital_sol"] = round(c["sel_capital_eur"] / sol_eur(), 4)
    deja = {p["addr"] for p in pos if now - p["t"] < 3 * 86400}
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
        j = {"publie": True, "symbol": t["symbol"], "tag": t.get("tag") or t.get("tag_test"), "addr": t["addr"],
             "t0": now, "p0": t["price"], "liq0": t.get("liq") or 0}
        entrainement.avancer(j, t["price"], t.get("liq") or 0, now, c, cles=[METHODE])
        p = {"addr": t["addr"], "symbol": t["symbol"], "t": now, "mise": c["sel_mise"], "note": t["note"],
             "source": "vraie alerte" if t.get("tag") else {"radar": "radar 📡", "nouv": "nouvelle source 🆕"}.get(t.get("src_test"), "entrée plus tôt ⏩"),
             "url": t.get("url"), "j": j,
             # observation anti-rug : la fiche Rugcheck au moment de l'achat (rien n'est decide avec, pour l'instant)
             "sec": ((t.get("securite") or {}).get("infos") or (d.get("sec") or {}).get(t["addr"], {}).get("infos"))}
        pos.append(p)
        deja.add(t["addr"])
        demande_robot(t, now)   # le robot d'achat suit ce wallet si « achat_top » est coché
        b = bilan(d, c)
        envoyer(f"{TETE}\n🛒 <b>ACHAT</b> — {sol(c['sel_mise'])}\n💎 <b>{html.escape(t['symbol'])}</b> {bot.rond(j['tag'])}   ⭐ <b>{t['note']}/100</b>\n\n"
                f"💰 Vaut <b>{scanner.fmt_usd(t['mc'])}</b> · créé il y a {bot.duree(t['age_h'])}\n"
                f"📈 {bot.pc(t.get('h1p'))} sur 1 h · {bot.pc(t.get('h24p'))} sur 24 h\n"
                f"🔎 Trouvé par : {p['source']}\n"
                f"🎯 Revente : moitié à ×2 · revend à ×1 si ça retombe après ×1,5 · stop −50 %\n\n"
                f"💼 Solde {sol(b['solde'])} · {b['ouverts']}/{c['sel_max']} achats en cours\n"
                f"📊 <a href=\"{html.escape(t.get('url') or '')}\">DexScreener</a>\n<code>{html.escape(t['addr'])}</code>")
        antirug_achat(p, c)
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
    d["positions"] = [p for p in pos if ouverte(p) or now - p["t"] < 30 * 86400]
    d["bilan"] = bilan(d, c)
    ecrire(d)
