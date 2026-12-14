# HANDOFF — Journal de relais Claude ↔ Antigravity

Mettre à jour **avant de s'arrêter**. Le plus récent en haut. Garder seulement les sujets ouverts : supprimer une entrée quand sa PR est fusionnée.

Modèle :

```
## AAAA-MM-JJ HH:MM — <Claude|Antigravity> — <sujet>
- Branche / PR : claude/<sujet> — #<n> (brouillon|prête|fusionnée)
- En cours : ...
- Fichiers touchés : ...
- Prochaine étape : ...
- Attention : (conflit possible, test cassé, décision attendue de Brice)
```

---

## 2026-12-14 01:10 — Claude → Antigravity — Vidéo de démo pour la revue Meta
- Branche / PR : claude/project-thread-h0rurv (brouillon, basée sur #29)
- À faire par Antigravity (demande de Brice) : filmer la démo décrite dans `docs/META_REVIEW_DEMO.md`.
- Attention : la publication des Reels par l'API échoue chez Meta (2207085), filmer seulement les étapes 1 à 3 pour l'instant. Pas de post public ni d'envoi de la revue sans accord de Brice.

## 2026-12-12 17:30 — Claude — Meta : connexion Instagram directe pour tous les clients
- Branche / PR : claude/project-thread-snt2d8 (brouillon, basée sur #28)
- Fait : app Meta « ClipRoll » créée (ID 1527700435891323, compte FB secondaire de Brice, mode dev), cas d'usage Instagram + Pages, URI relais. Meta n'offre plus « Instagram Login » aux nouvelles apps : code = fournisseur OAuth `ig` en « connexion unifiée » (Facebook Login for Business + config_id 29368481226155154, jeton system user sans expiration, `/me/assigned_instagram_accounts`) dans `core/social_publisher.py` + relais (`META_IG_CONFIG_ID`). Portefeuille business « Cliproll » créé (id 1467246845561950), vérification non lancée.
- 12/12 18h30 : connexion réussie en local avec le compte IG dédié cliproll.app (toujours « Continuer avec Facebook », jamais Instagram : sinon session Meta Business sans rôle → « Application non active »). Publication test : rupload échoue sur les Reels ~60 s (ProcessingFailedError, Meta coupe à ~35 s) ; une vidéo courte passe l'envoi mais `media_publish` renvoie 2207085 « Fatal » = bug Meta connu sur les Reels en connexion unifiée depuis début décembre.
- 14/12 : Reel toujours refusé (2207085, signalé sur le forum Meta). Publication d'IMAGE Instagram ajoutée (sélecteur « Format Instagram » dans Publier, `public_image_url`), utilisée pour la démo de revue Meta (vrai screencast sous-titré anglais `~/Downloads/cliproll-meta-review-demo.mp4`, post réel `https://www.instagram.com/p/Dg6QagXiE3C/`). Config de connexion réduite à `instagram_basic` + `instagram_content_publish` ; plateforme Site web (`https://cliproll.app/`) ajoutée ; icône et domaine posés. Vérif entreprise envoyée. **Revue d'app soumise (`submission_id 1529181955743171`, statut `Examen en cours`)** pour `instagram_basic`, `instagram_content_publish`, `public_profile`.
- Ajouté : dépôt temporaire R2 via le relais (`/media/upload`, GET `/media/<clé>.mp4`, DELETE) ; ClipRoll l'utilise pour Instagram si le relais annonce `media` et qu'il a une licence (édition publique) ou `CLIPOA_MEDIA_TOKEN` / `relay.media_token` (perso), sinon repli rupload. Tests : `tests/test_instagram_relay_media.py`.
- Pour activer R2 (Brice) : bucket R2 + binding `MEDIA_BUCKET` sur le Worker clipoa-oauth, règle de cycle de vie « supprimer après 1 jour » sur le préfixe `ig/`, secret `MEDIA_UPLOAD_TOKEN` (mode perso), puis redéploiement.
- Prochaine étape : déploiement du relais `clipoa-oauth` (`META_IG_CONFIG_ID`), suivi de la revue d'app Meta (`1–2 semaines`) puis passage en mode Live, republier un Reel dès que Meta corrige 2207085.
- Attention : relais `clipoa-oauth` pas encore redéployé avec `oauth_relay_worker.js` à jour.

## 2026-12-08 22:30 — Claude — Audit complet de l'app
- Branche / PR : claude/project-thread-4d3sv0 (brouillon)
- Fait : publication YouTube/TikTok « à reconnecter » (jeton YouTube de Brice refusé par Google depuis le 29/11), accueil 0,7 s → 0,01 s (cache ElevenLabs + version Claude), connexion Claude revérifiée toutes les 5 min, vignettes vidéo chargées à l'affichage, photo TikTok expirée renouvelée, erreur yt-dlp lisible, message « serveur de licence injoignable », test bout en bout des mises à jour. 351 tests OK.
- Fichiers touchés : core/social_publisher.py, core/voice_engine.py, core/claude_bridge.py, core/license.py, core/scraper.py, core/workspace.py, templates/index.html, tests/test_social_reconnect.py, tests/test_audit_fixes.py, tests/test_updater.py, tests/test_license.py
- 2e passe (écrans + code) : faux script quand Claude ne répond pas supprimé (erreur claire, démo seulement avec CLIPOA_DEMO_FALLBACK=1), erreur CLI « Not logged in » plus jamais streamée comme script, styles 3D proposés avec three.js sans Blender, bouton « Actualiser le radar » rétabli (Concurrents), Statistiques attend la fin de la synchro avant l'audit, libellés Connexions/Publier, thème vide → défaut, erreurs de sauvegarde des tâches journalisées. 355 tests OK.
- Code mort supprimé (accord de Brice, 09/12) : 29 fonctions JS de index.html sans aucun appel, dont 9 qui n'étaient appelées que par d'autres fonctions mortes (presets, labo de script, scan de concurrent de l'ancienne interface, import de modèle de script). ~370 lignes en moins.
- Prochaine étape : Brice reconnecte YouTube (et Claude, déconnecté par erreur pendant l'audit). Décisions en attente : offre du site (paiement unique 39→99 €, sortie « 4 décembre ») contre Worker de licence en abonnement non déployé.
- Attention : tests de licence signés sautés sans le paquet `cryptography` (absent du venv et de requirements.txt).

## 2026-11-29 18:45 — Claude — Règles « Shorts viraux » (lot 1)
- Branche / PR : claude/project-thread-5bys6q (brouillon)
- Fait : 1re image = visage en gros plan qui réagit (prompt script, `scene_designer` + caméras de repli, Roblox, Ciné, three.js) ; plus d'« abonne-toi » au milieu, fin en « Commente UN MOT » ; titre 50 caractères max sans hashtag (hashtags retirés à l'extraction). Source : article X de Matheus Celtic (anecdotique, voir HISTORIQUE).
- Aussi : règles de rétention (réponse gardée pour la fin, relances de curiosité, boucle fin→début, cadre tiré de la vie du spectateur) + modèle livré « Et si… ? » (`et_si`, en option dans la liste des modèles).
- Fichiers touchés : core/script_template.py, core/scene_designer.py, core/style_plugins.py, core/cine_director.py, core/claude_bridge.py, tests/test_viral_rules.py, templates/index.html
- Prochaine étape : vérifier sur la prochaine vraie vidéo que le plan 0:00 est bien un visage. Lot 2 non fait (publication YouTube programmée, case contenu IA, miniature de série) : attend l'accord de Brice.

## 2026-11-29 15:25 — Claude — Rendu 3D rapide three.js + voix française conçue (fusionné)
- Branche / PR : claude/project-thread-r8xpaq, PR #24 fusionnée dans main
- Fait : moteur `core/fast3d_render.py` + `core/fast3d/scene.js` à la place de Blender pour Roblox, Stickman, Explainer, Fête en folie (repli Blender, `CLIPOA_FAST3D=0` coupe) ; marche aussi sans Blender installé (`ShortCrewPipeline._can_render_3d`). Mesuré sur le Mac : 33 s de Stickman rendues en 19 s. Corrections après 3 vidéos test (ciel, bonnet, lunettes, liseré de nuit, enseigne CTA, textes en double).
- Voix : bouton « Créer ma voix française » dans Mes voix (`core/voice_design.py`, routes `/api/elevenlabs/design-voice` et `save-voice`) : voix conçue sur le compte de l'utilisateur, acceptée par l'API même en offre gratuite (les voix de la bibliothèque y sont refusées).
- Restes connus : pose « assis » en Stickman, sol de nuit vide, objets absents de PROP_KINDS (fusée, ciseaux…).

## 2026-11-28 13:10 — Claude — Style « Carte animée » (géographie)
- Branche / PR : claude/project-thread-u5zcp0 (brouillon)
- En cours : nouveau style `carte_geo` (moteur Geo Kit MIT téléchargé au premier usage, voir HISTORIQUE). Rendu d'exemple sur le Mac dans le worktree `../cliproll-claude-geo`.
- Fichiers touchés : core/geo_engine.py, core/geo_kit_manifest.json, core/style_plugins.py, core/pipeline.py, core/production_method.py, tests/test_geo_map.py, assets/style_covers/carte_geo.jpg, assets/style_refs/carte_geo.mp4
- Aussi dans cette PR : pub fictive dans les scripts corrigée (`core/personality.py` : fiche Entreprise vide ou restée sur un exemple = aucun bloc ; `cliproll_personality.js` : un exemple remplit le formulaire sans l'enregistrer).
- Prochaine étape : choix Haute qualité/Rapide pas encore proposé dans la Fabrique pour ce style (index.html non touché). Exemple `assets/style_refs/carte_geo.mp4` = rendu muet de démo (13 s) : Brice ne veut plus de rendus d'exemple (tokens).

## 2026-11-28 13:20 — Antigravity — Préparation lancement ClipRoll + soumission TikTok
- Branche / PR : `main` (à pousser après validation de Brice)
- Fait :
  - **TikTok Developers** (`App ID: 7711719984922068999`) : domaine `cliproll.app` vérifié par DNS Cloudflare, logo `1024×1024`, Login Kit (`user.info.basic`) + Content Posting API (`video.upload` + Direct Post `video.publish`), vidéo démo Sandbox sous-titrée en anglais (`cliproll_tiktok_review_demo.mp4`), **soumis et en statut `In review`**.
  - **Barre de fabrication 15 s** (`8c57ca1`, poussé sur `origin/main`) : auto-masquage après 15 s hors Fabrique + bouton « Voir dans Fabrique ».
  - **Correctifs lancement** :
    - `core/blender_engine.py` : remplacement de `select.select` par un thread lecteur + `queue.Queue` (corrige le crash Blender sous Windows).
    - `core/social_publisher.py` : `tiktok_chunk_plan` conforme à la spec TikTok pour les vidéos > 64 Mo (chunks de 10 Mo, `floor`, dernier chunk absorbe le reste `<= 128 Mo`, plus de dernier chunk < 5 Mo rejeté).
    - `storage/settings.json` local : personnalité remise sur `creator` (c'est le mode `business` / `Atelier Nuance` resté actif qui avait injecté le CTA coiffeur dans le test `Fête en folie`).
- Fichiers touchés : `core/blender_engine.py`, `core/social_publisher.py`, `tests/test_tiktok_publish_ux.py`, `docs/HANDOFF.md`
- Prochaine étape :
  - Attendre la validation TikTok (`In review`, mail sur `bricemialonpro@gmail.com`).
  - Meta for Developers : verrou de confiance « appareil inhabituel » en cours (réessayer dans 2–3 jours pour Instagram Reels / Facebook).
  - Déploiement Stripe / D1 + waitlist quand Brice valide l'offre et les dates.
- Attention : `http://localhost:8080/` tourne désormais directement depuis `main` (`/Users/brice/.gemini/antigravity/scratch/shortcrew_clone`).
