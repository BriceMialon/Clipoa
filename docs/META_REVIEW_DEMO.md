# Vidéo de démo pour la revue d'app Meta (connexion Instagram)

Demandée par Brice le 14/12/2026, à réaliser par **Gemini (Antigravity)**. Même méthode que la démo TikTok (`docs/TIKTOK_REVIEW_DEMO.md`).

Il faut un **vrai enregistrement d'écran** de ClipRoll. Ne rien simuler, ne pas générer d'écran, ne pas montrer un résultat qui n'a pas eu lieu.

## Contexte
- App Meta « ClipRoll » (ID 1527700435891323), compte Instagram de test `cliproll.app`.
- Autorisations à montrer : `instagram_basic` et `instagram_content_publish`. La liste finale se décide avec Brice ; chaque autorisation demandée doit se voir dans la vidéo.
- ClipRoll tourne sur `http://localhost:8080`, branche `claude/project-thread-snt2d8`.

## Point bloquant
Meta refuse la publication des Reels par l'API (HTTP 400, code -1, sous-code 2207085) : échecs le 12/12 et le 14/12. La publication d'une image marche. La fin de la démo (étapes 4 et 5) ne peut être filmée qu'une fois ce bug réglé. D'ici là, filmer les étapes 1 à 3 et s'arrêter là.

## Script (2 min environ, 1080p, sous-titres en anglais)
1. **Ouverture** : ouvrir ClipRoll. « ClipRoll is a desktop app that creates short videos and publishes them to the user's own Instagram account. »
2. **Connexion** : Connexions → Instagram → se connecter. Laisser 3 s sur la page Meta qui liste les autorisations. Brice saisit lui-même ses identifiants (à couper au montage) et accepte.
3. **Compte et vidéo** : montrer `@cliproll.app` connecté (`instagram_basic`), puis ouvrir et lire une vidéo déjà prête.
4. **Publication** (après le bug) : Publier → Instagram, écrire la légende, maintenir « Publier », montrer le statut de réussite (`instagram_content_publish`).
5. **Preuve** (après le bug) : ouvrir le profil `cliproll.app` sur Instagram et montrer le Reel.

## Limites
- Aucun post public sans l'accord de Brice au moment de publier.
- Ne pas envoyer la revue à Meta : Brice valide la vidéo d'abord.
- Aucun jeton, clé, mot de passe ni e-mail visible à l'image. Ne pas modifier `storage/`.
- Fichier final : `~/Downloads/gemini agent/cliproll_meta_review_demo.mp4`.
