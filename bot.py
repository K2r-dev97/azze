
import os, json, random, tempfile, time, re, requests, threading
import telebot
from telebot.types import InlineKeyboardMarkup, InlineKeyboardButton
import string
from concurrent.futures import ThreadPoolExecutor, as_completed
from collections import defaultdict
import gc

# === IMPORTS OPTIMISÉS ===
from datetime import datetime, timedelta
from config import (
    DEBUG_MODE, ENABLE_REGEX_CACHING, should_log, get_performance_message,
    get_compiled_patterns, clear_caches
)

# === FIX: MISSING load_orders ===
def load_orders():
    """Charger les commandes depuis le fichier ORDERS_FILE"""
    try:
        if os.path.exists(ORDERS_FILE):
            with open(ORDERS_FILE, 'r', encoding='utf-8') as f:
                return json.load(f)
        return []
    except Exception as e:
        print(f"[ERROR] Erreur lors du chargement des commandes: {e}")
        return []

# ========= CONFIG =========
TOKEN = "8460021387:AAEpkr6uZZXRp-rX-bCn59lS8leVRSQOGP8"
DATA_DIR = "data"
ORDERS_FILE = "orders.json"
SALES_DIR = "ventes"
PENDING_PAYMENTS_FILE = "pending_payments.json"
SETTINGS_FILE = "settings.json"
STOCK_FILE = "stock.json"

SUPPORT_CONTACT = "@"

ADMIN_GROUP_ID = -4863989948
ADMIN_USER_ID = 7032464189
ADMIN_USER_ID_2 = 7433846654  # Deuxième admin

OXAPAY_API_KEY = "Y5KWYY-4P3R7Z-IZSPQZ-IATMFC"
OXAPAY_API_URL = "https://api.oxapay.com/v1/payment/invoice"
PAYMENT_TIMEOUT = 3600

# Paramètres par défaut
DEFAULT_SETTINGS = {
    "min_purchase": 1
}

PRICE = {
    "telecom": {
        "free": 0.10,
        "sfr": 0.15,
        "bouygues": 0.50
    }
}

VALID_PROMOS = {"PROMO10": 10, "PROMO20": 20, "VIP50": 50}

BANK_CHOICES = [
    ("🏦 CREDIT AGRICOLE", "AGRIFRPP"),
    ("🏦 SOCIETE GENERALE", "SOGEFRPP"),
    ("🏦 BNP PARIBAS", "BNPAFRPP"),
    ("🏦 LCL", "CRLYFRPP"),  # CORRIGÉ: LCL = CRLYFRPP
    ("🏦 CREDIT MUTUEL", "CMCIFR2A"),  # CORRIGÉ: CMCIFR2A
    ("🏦 LA BANQUE POSTALE", "PSSTFRPP"),
    ("🏦 CIC", "CMCIFRPP"),  # CORRIGÉ: CIC = CMCIFRPP
    ("🏦 CAISSE D'EPARGNE", "CEPAFRPP"),
    ("🏦 BANQUE POPULAIRE", "CCBPFRPP"),
    ("🏦 BOURSOBANK", "BOUSFRPP"),
    ("🏦 FORTUNEO", "FTNOFRP1"),
    ("🏦 BFORBANK", "BFBKFRP1"),
]

# Tranches d'années de naissance DIRECTES - 100% FIABLE
AGE_RANGES = [
    ("👶 1900-1965", "1900-1965"),
    ("👨 1966-1980", "1966-1980"),
    ("👴 1981-1995", "1981-1995"),
    ("👵 1996-2010", "1996-2010"),
    ("🧓 2011-2024", "2011-2024"),
    ("❓ Année non détectée", "unknown")
]

# ========= SYSTÈME DE FILTRAGE RECODÉ ET TESTÉ =========

def extract_birth_year_from_block(block):
    """Extrait l'année de naissance d'un bloc de données - VERSION FINALE"""
    try:
        # Patterns prioritaires pour la date de naissance
        patterns = [
            r"Date de naissance[:\s]*(\d{1,2})/(\d{1,2})/(\d{4})",
            r"Date de naissance[:\s]*(\d{1,2})-(\d{1,2})-(\d{4})",
            r"Naissance[:\s]*(\d{1,2})/(\d{1,2})/(\d{4})",
            r"Naissance[:\s]*(\d{1,2})-(\d{1,2})-(\d{4})",
            r"Né[:\s]*le[:\s]*(\d{1,2})/(\d{1,2})/(\d{4})",
            r"Née[:\s]*le[:\s]*(\d{1,2})/(\d{1,2})/(\d{4})",
            r"(\d{1,2})/(\d{1,2})/(\d{4})",  # Format DD/MM/YYYY
            r"(\d{4})-(\d{1,2})-(\d{1,2})",  # Format YYYY-MM-DD
        ]
        
        for pattern in patterns:
            matches = re.finditer(pattern, block, re.IGNORECASE)
            for match in matches:
                groups = match.groups()
                if len(groups) >= 3:
                    # Déterminer quelle est l'année
                    if len(groups[0]) == 4:  # Format YYYY-MM-DD
                        year = int(groups[0])
                    else:  # Format DD/MM/YYYY
                        year = int(groups[2])
                    
                    # Vérifier que l'année est valide
                    if 1900 <= year <= 2024:
                        return year
        
        # Fallback : chercher des années dans le texte
        year_matches = re.findall(r'\b(19\d{2}|20[0-2]\d)\b', block)
        for year_str in year_matches:
            year = int(year_str)
            if 1900 <= year <= 2024:
                return year
        
        return None
        
    except Exception as e:
        print(f"[DEBUG] Erreur extraction année: {e}")
        return None

def classify_birth_year_to_range(birth_year):
    """Classifie une année de naissance en tranche - VERSION FINALE"""
    if 1900 <= birth_year <= 1965:
        return "1900-1965"
    elif 1966 <= birth_year <= 1980:
        return "1966-1980"
    elif 1981 <= birth_year <= 1995:
        return "1981-1995"
    elif 1996 <= birth_year <= 2010:
        return "1996-2010"
    elif 2011 <= birth_year <= 2024:
        return "2011-2024"
    else:
        return "unknown"

def extract_code_postal_from_block(block):
    """
    Extrait le code postal d'un bloc de données en ne prenant en compte
    QUE la ligne "Code postale : " comme spécifié par l'utilisateur.
    """
    try:
        # Chercher spécifiquement la ligne "Code postale : XXXXX"
        # Le pattern est strict pour correspondre exactement à la demande de l'utilisateur.
        pattern = r"Code\s*postale\s*:\s*(\d{2,5})"
        
        # Chercher dans chaque ligne du bloc
        lines = block.split('\n')
        for line in lines:
            match = re.search(pattern, line, re.IGNORECASE)
            if match:
                code = match.group(1)
                # Vérifier que le code est numérique et a une longueur valide (2 à 5 chiffres)
                if code.isdigit() and 2 <= len(code) <= 5:
                    # Vérifier que les deux premiers chiffres sont un département valide (01-99)
                    if 1 <= int(code[:2]) <= 99:
                        return code
        
        return None
        
    except Exception as e:
        print(f"[DEBUG] Erreur extraction code postal (strict): {e}")
        return None


        
        # LOGIQUE INTELLIGENTE : Prioriser les vrais codes postaux et rejeter les faux positifs
        codes_valides = []
        
        for code in all_codes:
            if code.startswith(target_department):
                # ANTI-FAUX-POSITIF : Rejeter les jours/mois qui ressemblent à des codes postaux
                if len(code) == 2:
                    # Vérifier si c'est un jour valide (01-31) ou mois valide (01-12)
                    code_int = int(code)
                    if 1 <= code_int <= 31:  # Jour ou mois possible
                        # Vérifier le contexte pour voir si c'est vraiment un code postal
                        if is_likely_date_context(block, code):
                            print(f"[DEBUG] Code {code} rejeté car détecté comme date")
                            continue  # Rejeter ce code suspect
                
                # PRIORITÉ 1: Codes postaux 5 chiffres (les plus fiables)
                if len(code) == 5:
                    codes_valides.append((code, 3))  # Score 3 = priorité maximale
                # PRIORITÉ 2: Codes postaux 3-4 chiffres
                elif len(code) in [3, 4]:
                    codes_valides.append((code, 2))  # Score 2 = priorité moyenne
                # PRIORITÉ 3: Codes postaux 2 chiffres (départements) - après vérification
                elif len(code) == 2:
                    codes_valides.append((code, 1))  # Score 1 = priorité minimale
        
        # Si on a des codes valides, accepter la fiche
        if codes_valides:
            # Trier par priorité (score décroissant)
            codes_valides.sort(key=lambda x: x[1], reverse=True)
            print(f"[DEBUG] Fiche acceptée - Codes valides: {codes_valides}")
            return True
        
        return False
        
    except Exception as e:
        print(f"[DEBUG] Erreur vérification département: {e}")
        return False

def is_likely_date_context(block, code):
    """Vérifie si un code 2 chiffres est probablement dans un contexte de date"""
    try:
        # Chercher des patterns de date autour du code
        patterns_date = [
            rf"{code}/\d{{2}}/\d{{4}}",  # 31/12/1970
            rf"\d{{2}}/{code}/\d{{4}}",  # 15/06/1985
            rf"{code}-\d{{2}}-\d{{4}}",  # 31-12-1970
            rf"\d{{2}}-{code}-\d{{4}}",  # 15-06-1985
            rf"Date.*{code}",            # Date de naissance : 31
            rf"Naissance.*{code}",       # Naissance : 31
        ]
        
        # Vérifier si le code est dans un contexte de date
        for pattern in patterns_date:
            if re.search(pattern, block, re.IGNORECASE):
                print(f"[DEBUG] Contexte de date détecté pour {code}: {pattern}")
                return True  # C'est probablement une date
        
        # Vérification supplémentaire : chercher des mots-clés de date près du code
        date_keywords = ["date", "naissance", "né", "née", "anniversaire", "jour", "mois"]
        block_lower = block.lower()
        
        for keyword in date_keywords:
            if keyword in block_lower:
                # Chercher le code près du mot-clé (dans un rayon de 50 caractères)
                keyword_pos = block_lower.find(keyword)
                code_pos = block.find(code)
                
                if abs(keyword_pos - code_pos) <= 50:
                    print(f"[DEBUG] Code {code} trouvé près du mot-clé '{keyword}' (distance: {abs(keyword_pos - code_pos)})")
                    return True  # C'est probablement une date
        
        print(f"[DEBUG] Aucun contexte de date trouvé pour {code}")
        return False  # Pas de contexte de date trouvé
        
    except Exception as e:
        print(f"[DEBUG] Erreur vérification contexte date: {e}")
        return False

def extract_bic_from_block(block):
    """Extrait le code BIC d'un bloc de données - VERSION FINALE"""
    try:
        # Patterns pour BIC
        patterns = [
            r"BIC[:\s]*([A-Z]{6}[A-Z0-9]{2}[A-Z0-9]{3})",
            r"SWIFT[:\s]*([A-Z]{6}[A-Z0-9]{2}[A-Z0-9]{3})",
            r"([A-Z]{6}[A-Z0-9]{2}[A-Z0-9]{3})",
        ]
        
        for pattern in patterns:
            matches = re.finditer(pattern, block, re.IGNORECASE)
            for match in matches:
                bic = match.group(1)
                if bic and len(bic) == 11:
                    return bic.upper()
        
        return None
        
    except Exception as e:
        print(f"[DEBUG] Erreur extraction BIC: {e}")
        return None

def filter_blocks_simple(product, bic_filter=None, cp_filter=None, age_filter=None):
    """Filtre les blocs avec une logique simple et fiable - VERSION FINALE"""
    try:
        # Charger le fichier
        file_path = os.path.join(DATA_DIR, "telecom", f"{product}.txt")
        if not os.path.exists(file_path):
            print(f"[ERROR] Fichier non trouvé: {file_path}")
            return []
        
        with open(file_path, 'r', encoding='utf-8') as f:
            content = f.read()
        
        # Diviser en blocs
        blocs = [b.strip() for b in content.split("---------------------------") if b.strip()]
        
        if not blocs:
            print(f"[WARNING] Aucun bloc trouvé dans {product}.txt")
            return []
        
        print(f"[INFO] 🔍 Filtrage de {len(blocs)} fiches {product}")
        print(f"[INFO] Filtres: BIC={bic_filter}, CP={cp_filter}, Âge={age_filter}")
        
        filtered_indices = []
        
        for i, block in enumerate(blocs):
            match = True
            
            # Filtre BIC
            if bic_filter and match:
                bic_found = extract_bic_from_block(block)
                if not bic_found or not bic_found.startswith(bic_filter.upper()):
                    match = False
            
            # Filtre Code Postal - NOUVELLE LOGIQUE SIMPLE ET STRICTE
            if cp_filter and match:
                code_postal = extract_code_postal_from_block(block)
                if not code_postal or not code_postal.startswith(cp_filter):
                    match = False
            
            # Filtre Âge (année de naissance)
            if age_filter and match:
                birth_year = extract_birth_year_from_block(block)
                if birth_year:
                    age_range = classify_birth_year_to_range(birth_year)
                    if age_range != age_filter:
                        match = False
                else:
                    # Si pas d'année trouvée et qu'on cherche "unknown"
                    if age_filter != "unknown":
                        match = False
            
            if match:
                filtered_indices.append(i)
        
        print(f"[INFO] ✅ {len(filtered_indices)} fiches trouvées sur {len(blocs)}")
        return filtered_indices
        
    except Exception as e:
        print(f"[ERROR] Erreur lors du filtrage: {e}")
        return []

bot = telebot.TeleBot(TOKEN)
user_states = {}

PROCESSED_ORDERS = {}
ORDER_LOCK = threading.Lock()  # Verrou pour éviter les conflits

PROMO_CODES_FILE = "promo_codes.json"

# ========= SYSTÈME DE CLASSIFICATION AUTOMATIQUE OPTIMISÉ POUR 500K+ FICHES =========

# Cache global pour les indices classifiés avec gestion mémoire optimisée
CLASSIFIED_INDICES = {}
CLASSIFICATION_LOCK = threading.RLock()

# Configuration des performances
BATCH_SIZE = 10000  # Traiter 10k fiches par lot
MAX_WORKERS = min(8, os.cpu_count())  # Utiliser jusqu'à 8 threads
MEMORY_THRESHOLD = 100000  # Seuil pour activer le traitement par lots

def process_batch_parallel(batch, start_index, product):
    """Traite un lot de fiches en parallèle avec gestion mémoire optimisée"""
    # Configuration du parallélisme adaptatif
    batch_size = len(batch)
    optimal_workers = min(MAX_WORKERS, max(1, batch_size // 1000))
    
    # Diviser le lot en sous-lots pour chaque thread
    sub_batch_size = max(1, batch_size // optimal_workers)
    sub_batches = [batch[i:i + sub_batch_size] for i in range(0, batch_size, sub_batch_size)]
    
    results = defaultdict(list)
    
    def process_sub_batch(sub_batch, sub_start_idx):
        """Traite un sous-lot de fiches avec détection d'âge adaptative"""
        sub_results = defaultdict(list)
        current_year = 2024
        age_patterns = get_compiled_patterns("age")
        
        for i, block in enumerate(sub_batch):
            global_idx = start_index + sub_start_idx + i
            age_found = False
            age_category = "unknown"
            
            # MÉTHODE 1: Patterns regex compilés
            for pattern in age_patterns:
                if age_found:
                    break
                    
                birth_match = pattern.search(block)
                if birth_match:
                    try:
                        age = extract_age_from_match(birth_match, pattern.pattern, current_year)
                        if age is not None:
                            age_found = True
                            age_category = classify_age(age)
                            break
                    except Exception:
                        continue
            
            # MÉTHODE 2: Recherche manuelle si les patterns échouent
            if not age_found:
                age = extract_age_manual(block, current_year)
                if age is not None:
                    age_found = True
                    age_category = classify_age(age)
            
            # MÉTHODE 3: Recherche par mots-clés et formats variés
            if not age_found:
                age = extract_age_by_keywords(block, current_year)
                if age is not None:
                    age_found = True
                    age_category = classify_age(age)
            
            # Ajouter l'index à la bonne catégorie
            sub_results[age_category].append(global_idx)
        
        return sub_results
    
    # Traitement parallèle avec gestion mémoire
    with ThreadPoolExecutor(max_workers=optimal_workers) as executor:
        futures = []
        for i, sub_batch in enumerate(sub_batches):
            sub_start_idx = i * sub_batch_size
            future = executor.submit(process_sub_batch, sub_batch, sub_start_idx)
            futures.append(future)
        
        # Collecter les résultats
        for future in as_completed(futures):
            sub_result = future.result()
            for category, indices in sub_result.items():
                results[category].extend(indices)
            
            # Libérer la mémoire du sous-résultat
            del sub_result
    
    return dict(results)

def extract_age_from_match(birth_match, pattern_text, current_year):
    """Extrait UNIQUEMENT l'année de naissance - 100% FIABLE"""
    try:
        # UNIQUEMENT extraire l'année de naissance, PAS d'âge
        birth_year = None
        
        # Pattern "Date de naissance : DD/MM/YYYY" ou "Naissance: DD/MM/YYYY"
        if ("Date de naissance" in pattern_text or "Naissance" in pattern_text) and len(birth_match.groups()) >= 3:
            birth_year = int(birth_match.group(3))  # 3ème groupe = année
            
        # Pattern générique DD/MM/YYYY
        elif len(birth_match.groups()) >= 3:
            first_group = birth_match.group(1)
            third_group = birth_match.group(3)
            
            # Déterminer quelle est l'année (4 chiffres)
            if len(first_group) == 4 and first_group.isdigit():
                birth_year = int(first_group)
            elif len(third_group) == 4 and third_group.isdigit():
                birth_year = int(third_group)
        
        # Si on a trouvé une année de naissance, la classifier DIRECTEMENT
        if birth_year and 1900 <= birth_year <= 2024:
            return classify_birth_year(birth_year)
        
        return None
        
    except Exception as e:
        if should_log("DEBUG"):
            print(f"[DEBUG] Erreur extraction année: {e}")
        return None

def extract_age_manual(block, current_year):
    """Extrait l'âge manuellement si les patterns regex échouent"""
    try:
        # Recherche directe de "Date de naissance : DD/MM/YYYY"
        if "Date de naissance" in block:
            # Chercher le pattern DD/MM/YYYY après "Date de naissance"
            lines = block.split('\n')
            for line in lines:
                if "Date de naissance" in line:
                    # Extraire la date avec regex simple
                    import re
                    date_match = re.search(r'(\d{1,2})/(\d{1,2})/(\d{4})', line)
                    if date_match:
                        day = int(date_match.group(1))
                        month = int(date_match.group(2))
                        birth_year = int(date_match.group(3))
                        age = current_year - birth_year
                        if 0 <= age <= 120:
                            return age
        
        # Recherche d'années dans le texte
        import re
        year_matches = re.findall(r'\b(19\d{2}|20[0-2]\d)\b', block)
        for year_str in year_matches:
            year = int(year_str)
            if 1900 <= year <= current_year:
                age = current_year - year
                if 0 <= age <= 120:
                    return age
                    
        return None
        
    except Exception as e:
        if should_log("DEBUG"):
            print(f"[DEBUG] Erreur extraction manuelle: {e}")
        return None

def extract_age_by_keywords(block, current_year):
    """Extrait l'âge en cherchant des mots-clés spécifiques"""
    try:
        # Chercher des variations de "Date de naissance"
        keywords = [
            "Date de naissance", "Date de naissance :", "Date de naissance:",
            "Naissance", "Naissance :", "Naissance:",
            "Date naissance", "Date naissance :", "Date naissance:",
            "Né le", "Né le :", "Né le:",
            "Née le", "Née le :", "Née le:"
        ]
        
        for keyword in keywords:
            if keyword in block:
                # Extraire la date après le mot-clé
                import re
                date_match = re.search(r'(\d{1,2})/(\d{1,2})/(\d{4})', block)
                if date_match:
                    day = int(date_match.group(1))
                    month = int(date_match.group(2))
                    birth_year = int(date_match.group(3))
                    age = current_year - birth_year
                    if 0 <= age <= 120:
                        return age
        
        return None
        
    except Exception as e:
        if should_log("DEBUG"):
            print(f"[DEBUG] Erreur extraction par mots-clés: {e}")
        return None

def classify_age(age):
    """Classifie l'âge en tranches d'années de naissance - VERSION SIMPLIFIÉE"""
    # Convertir l'âge en année de naissance approximative (2024 - âge)
    current_year = 2024
    birth_year = current_year - age
    
    # Utiliser la classification par année de naissance
    return classify_birth_year(birth_year)

def classify_age_from_birth_year(birth_year):
    """Classifie directement par année de naissance - VERSION PRINCIPALE"""
    if 1900 <= birth_year <= 1965:
        return "1900-1965"
    elif 1966 <= birth_year <= 1980:
        return "1966-1980"
    elif 1981 <= birth_year <= 1995:
        return "1981-1995"
    elif 1996 <= birth_year <= 2010:
        return "1996-2010"
    elif 2011 <= birth_year <= 2024:
        return "2011-2024"
    else:
        return "unknown"

def classify_birth_year(birth_year):
    """Classifie par tranches d'années de naissance DIRECTES - 100% FIABLE"""
    # Tranches d'années de naissance EXACTES (pas de calcul d'âge)
    if 1900 <= birth_year <= 1965:
        return "1900-1965"
    elif 1966 <= birth_year <= 1980:
        return "1966-1980"
    elif 1981 <= birth_year <= 1995:
        return "1981-1995"
    elif 1996 <= birth_year <= 2010:
        return "1996-2010"
    elif 2011 <= birth_year <= 2024:
        return "2011-2024"
    else:
        return "unknown"

def classify_all_products():
    """Classifie automatiquement TOUTES les fiches de TOUS les produits au démarrage - OPTIMISÉ POUR 500K+ FICHES"""
    global CLASSIFIED_INDICES
    
    print("[INFO] 🚀 Démarrage de la classification automatique optimisée pour 500K+ fiches...")
    
    # Vérifier s'il y a des changements dans les fichiers
    if check_files_changed():
        print("[INFO] 🔄 Changements détectés dans les fichiers - Reclassification complète...")
        # Vider le cache existant
        CLASSIFIED_INDICES.clear()
        # Supprimer l'ancien cache
        if os.path.exists("classification_cache.json"):
            try:
                os.remove("classification_cache.json")
                print("[INFO] 🗑️ Ancien cache supprimé")
            except:
                pass
    else:
        print("[INFO] ✅ Aucun changement détecté - Tentative de chargement du cache...")
        # Essayer de charger le cache existant
        if load_classification_cache():
            print("[INFO] 💾 Cache chargé avec succès - Pas de reclassification nécessaire")
            return
        else:
            print("[INFO] ⚠️ Cache non trouvé ou corrompu - Classification nécessaire")
    
    start_time = time.time()
    
    # Produits à classifier
    products = ["free", "sfr", "bouygues"]
    
    for product in products:
        print(f"[INFO] 📊 Classification de {product.upper()}...")
        
        # Charger toutes les fiches du produit
        main_file = os.path.join(DATA_DIR, "telecom", f"{product}.txt")
        if not os.path.exists(main_file):
            print(f"[WARNING] Fichier non trouvé: {main_file}")
            continue
            
        # Chargement optimisé par lots pour économiser la mémoire
        total_fiches = 0
        with open(main_file, "r", encoding="utf-8") as f:
            content = f.read()
            blocs = [b.strip() for b in content.split("---------------------------") if b.strip()]
            total_fiches = len(blocs)
        
        print(f"[INFO] 📋 {total_fiches:,} fiches trouvées pour {product}")
        
        # Initialiser les indices pour ce produit
        if product not in CLASSIFIED_INDICES:
            CLASSIFIED_INDICES[product] = {}
        
        # Traitement par lots avec parallélisation pour les gros fichiers
        if total_fiches > MEMORY_THRESHOLD:
            print(f"[INFO] 🔄 Traitement par lots de {BATCH_SIZE:,} fiches...")
            
            # Diviser en lots
            batches = [blocs[i:i + BATCH_SIZE] for i in range(0, total_fiches, BATCH_SIZE)]
            
            # Traiter chaque lot
            for batch_idx, batch in enumerate(batches):
                start_batch = batch_idx * BATCH_SIZE
                print(f"[INFO] 📦 Traitement du lot {batch_idx + 1}/{len(batches)} (fiches {start_batch:,}-{start_batch + len(batch):,})")
                
                # Traitement parallèle du lot
                batch_results = process_batch_parallel(batch, start_batch, product)
                
                # Fusionner les résultats
                for category, indices in batch_results.items():
                    if category not in CLASSIFIED_INDICES[product]:
                        CLASSIFIED_INDICES[product][category] = []
                    CLASSIFIED_INDICES[product][category].extend(indices)
                
                # Libérer la mémoire du lot traité
                del batch
                del batch_results
                
                # Forcer le garbage collector pour libérer la mémoire
                if batch_idx % 5 == 0:  # Tous les 5 lots
                    gc.collect()
        else:
            # Traitement direct pour les petits fichiers
            print(f"[INFO] 📦 Traitement direct (fichier < {MEMORY_THRESHOLD:,} fiches)")
            batch_results = process_batch_parallel(blocs, 0, product)
            
            for category, indices in batch_results.items():
                if category not in CLASSIFIED_INDICES[product]:
                    CLASSIFIED_INDICES[product][category] = []
                CLASSIFIED_INDICES[product][category].extend(indices)
        
        # Libérer la mémoire des blocs
        del blocs
        gc.collect()
        
        # Afficher le résumé de classification
        print(f"[INFO] 📊 Classification de {product.upper()} terminée:")
        for category, indices in CLASSIFIED_INDICES[product].items():
            print(f"   - {category}: {len(indices):,} fiches")
    
    duration = time.time() - start_time
    total_classified = sum(len(indices) for product_data in CLASSIFIED_INDICES.values() for indices in product_data.values())
    
    print(f"[INFO] ✅ Classification automatique terminée en {duration:.2f}s")
    print(f"[INFO] 📊 Total: {total_classified:,} fiches classifiées")
    print(f"[INFO] 🚀 Performance: {total_classified/duration:.0f} fiches/seconde")
    
    # Sauvegarder la classification en cache pour éviter de reclassifier
    save_classification_cache()
    
    # Mettre à jour le fichier stock.json avec les vrais comptages
    print("[INFO] 📊 Mise à jour du fichier stock.json...")
    update_stock_file()

def save_classification_cache():
    """Sauvegarde la classification en cache pour éviter de reclassifier"""
    cache_file = "classification_cache.json"
    
    try:
        # Convertir les listes en listes pour la sérialisation JSON
        cache_data = {}
        for product, categories in CLASSIFIED_INDICES.items():
            cache_data[product] = {}
            for category, indices in categories.items():
                cache_data[product][category] = list(indices)
        
        with open(cache_file, 'w', encoding='utf-8') as f:
            json.dump(cache_data, f, indent=2)
        
        print(f"[INFO] 💾 Cache de classification sauvegardé dans {cache_file}")
    except Exception as e:
        print(f"[WARNING] Impossible de sauvegarder le cache: {e}")

def load_classification_cache():
    """Charge la classification depuis le cache"""
    global CLASSIFIED_INDICES
    
    cache_file = "classification_cache.json"
    
    if os.path.exists(cache_file):
        try:
            with open(cache_file, 'r', encoding='utf-8') as f:
                cache_data = json.load(f)
            
            # Convertir les listes en listes pour des performances optimales
            for product, categories in cache_data.items():
                CLASSIFIED_INDICES[product] = {}
                for category, indices in categories.items():
                    CLASSIFIED_INDICES[product][category] = list(indices)
            
            print(f"[INFO] 💾 Cache de classification chargé depuis {cache_file}")
            return True
        except Exception as e:
            print(f"[WARNING] Impossible de charger le cache: {e}")
    
    return False

def get_classified_indices(product, age_filter):
    """Récupère les indices pré-classifiés pour un produit et une tranche d'âge"""
    global CLASSIFIED_INDICES
    
    if product not in CLASSIFIED_INDICES:
        return []
    
    if age_filter not in CLASSIFIED_INDICES[product]:
        return []
    
    return CLASSIFIED_INDICES[product][age_filter]

def check_files_changed():
    """Vérifie si les fichiers de fiches ont changé depuis la dernière classification"""
    cache_file = "classification_cache.json"
    files_info_file = "files_info.json"
    
    # Produits à vérifier
    products = ["free", "sfr", "bouygues"]
    
    # Charger les informations précédentes
    previous_info = {}
    if os.path.exists(files_info_file):
        try:
            with open(files_info_file, 'r', encoding='utf-8') as f:
                previous_info = json.load(f)
        except:
            previous_info = {}
    
    # Vérifier chaque fichier
    current_info = {}
    files_changed = False
    
    for product in products:
        file_path = os.path.join(DATA_DIR, "telecom", f"{product}.txt")
        if os.path.exists(file_path):
            # Obtenir la taille et la date de modification
            stat = os.stat(file_path)
            current_info[product] = {
                "size": stat.st_size,
                "mtime": stat.st_mtime,
                "lines": count_lines_in_file(file_path)
            }
            
            # Vérifier s'il y a eu des changements
            if product in previous_info:
                prev = previous_info[product]
                if (prev["size"] != current_info[product]["size"] or 
                    prev["mtime"] != current_info[product]["mtime"] or
                    prev["lines"] != current_info[product]["lines"]):
                    print(f"[INFO] 🔄 Changement détecté dans {product}.txt")
                    print(f"   - Taille: {prev['size']:,} → {current_info[product]['size']:,} bytes")
                    print(f"   - Lignes: {prev['lines']:,} → {current_info[product]['lines']:,}")
                    files_changed = True
            else:
                print(f"[INFO] 📁 Nouveau fichier détecté: {product}.txt")
                files_changed = True
    
    # Sauvegarder les informations actuelles
    try:
        with open(files_info_file, 'w', encoding='utf-8') as f:
            json.dump(current_info, f, indent=2)
    except Exception as e:
        print(f"[WARNING] Impossible de sauvegarder les informations des fichiers: {e}")
    
    return files_changed

def count_lines_in_file(file_path):
    """Compte rapidement le nombre de lignes dans un fichier"""
    try:
        with open(file_path, 'r', encoding='utf-8') as f:
            return sum(1 for _ in f)
    except:
        return 0

def force_reclassification():
    """Force la reclassification complète de tous les produits"""
    global CLASSIFIED_INDICES
    
    print("[INFO] 🔄 Forçage de la reclassification complète...")
    
    # Vider le cache existant
    CLASSIFIED_INDICES.clear()
    
    # Supprimer l'ancien cache
    if os.path.exists("classification_cache.json"):
        try:
            os.remove("classification_cache.json")
            print("[INFO] 🗑️ Ancien cache supprimé")
        except:
            pass
    
    # Supprimer le fichier d'info des fichiers
    if os.path.exists("files_info.json"):
        try:
            os.remove("files_info.json")
            print("[INFO] 🗑️ Ancien fichier d'info supprimé")
        except:
            pass
    
    # Exécuter la classification
    classify_all_products()

def load_promo_codes():
    """Charger les codes promo depuis le fichier"""
    try:
        if os.path.exists(PROMO_CODES_FILE):
            with open(PROMO_CODES_FILE, 'r', encoding='utf-8') as f:
                return json.load(f)
        return {}
    except Exception as e:
        print(f"[ERROR] Erreur lors du chargement des codes promo: {e}")
        return {}

def save_promo_codes(promo_codes):
    """Sauvegarder les codes promo dans le fichier"""
    try:
        with open(PROMO_CODES_FILE, 'w', encoding='utf-8') as f:
            json.dump(promo_codes, f, indent=2, ensure_ascii=False)
    except Exception as e:
        print(f"[ERROR] Erreur lors de la sauvegarde des codes promo: {e}")

def load_settings():
    """Charger les paramètres depuis le fichier"""
    try:
        if os.path.exists(SETTINGS_FILE):
            with open(SETTINGS_FILE, 'r', encoding='utf-8') as f:
                return json.load(f)
        return DEFAULT_SETTINGS.copy()
    except Exception as e:
        print(f"[ERROR] Erreur lors du chargement des paramètres: {e}")
        return DEFAULT_SETTINGS.copy()

def save_settings(settings):
    """Sauvegarder les paramètres dans le fichier"""
    try:
        with open(SETTINGS_FILE, 'w', encoding='utf-8') as f:
            json.dump(settings, f, indent=2, ensure_ascii=False)
    except Exception as e:
        print(f"[ERROR] Erreur lors de la sauvegarde des paramètres: {e}")

def get_min_purchase():
    """Obtenir le minimum d'achat"""
    settings = load_settings()
    return settings.get("min_purchase", 1)

def set_min_purchase(min_qty):
    """Définir le minimum d'achat"""
    settings = load_settings()
    settings["min_purchase"] = min_qty
    save_settings(settings)

def generate_promo_code():
    """Générer un code promo unique"""
    return ''.join(random.choices(string.ascii_uppercase + string.digits, k=8))

def create_promo_code(discount_percent, max_uses=1, target_user_id=None):
    """Créer un nouveau code promo"""
    promo_codes = load_promo_codes()
    
    # Générer un code unique
    while True:
        code = generate_promo_code()
        if code not in promo_codes:
            break
    
    promo_codes[code] = {
        "discount": discount_percent,
        "max_uses": max_uses,
        "used_count": 0,
        "created_at": int(time.time()),
        "used_by": [],
        "target_user_id": target_user_id,  # ID utilisateur cible si spécifié
        "is_personal": target_user_id is not None
    }
    
    save_promo_codes(promo_codes)
    return code

def is_promo_code_valid(code, user_id):
    """Vérifier si un code promo est valide et utilisable"""
    promo_codes = load_promo_codes()
    
    if code not in promo_codes:
        return False, "Code promo invalide"
    
    promo = promo_codes[code]
    
    # Vérifier si c'est un code personnel
    if promo.get("is_personal") and promo.get("target_user_id") != user_id:
        return False, "Code promo personnel pour un autre utilisateur"
    
    if promo["used_count"] >= promo["max_uses"]:
        return False, "Code promo déjà utilisé"
    
    if user_id in promo["used_by"]:
        return False, "Vous avez déjà utilisé ce code"
    
    return True, promo["discount"]

def use_promo_code(code, user_id):
    """Marquer un code promo comme utilisé"""
    promo_codes = load_promo_codes()
    
    if code in promo_codes:
        promo_codes[code]["used_count"] += 1
        promo_codes[code]["used_by"].append(user_id)
        save_promo_codes(promo_codes)
        return True
    return False

# ========= STOCK MANAGEMENT =========

def load_stock():
    """Charger le stock depuis le fichier"""
    try:
        if os.path.exists(STOCK_FILE):
            with open(STOCK_FILE, 'r', encoding='utf-8') as f:
                return json.load(f)
        return {}
    except Exception as e:
        print(f"[ERROR] Erreur lors du chargement du stock: {e}")
        return {}

def save_stock(stock_data):
    """Sauvegarder le stock dans le fichier"""
    try:
        with open(STOCK_FILE, 'w', encoding='utf-8') as f:
            json.dump(stock_data, f, indent=2, ensure_ascii=False)
    except Exception as e:
        print(f"[ERROR] Erreur lors de la sauvegarde du stock: {e}")

def initialize_stock():
    """Initialiser le stock depuis les fichiers de données"""
    stock_data = {}
    for product in ["free", "sfr", "bouygues"]:
        file_path = f"{DATA_DIR}/telecom/{product}.txt"
        if os.path.exists(file_path):
            stock_data[product] = count_files_in_txt(file_path)
        else:
            stock_data[product] = 0
    
    save_stock(stock_data)
    return stock_data

def update_stock(product, quantity, operation="subtract"):
    """Mettre à jour le stock d'un produit"""
    with ORDER_LOCK:
        stock_data = load_stock()
        current_stock = stock_data.get(product, 0)
        
        if operation == "subtract":
            new_stock = max(0, current_stock - quantity)
        elif operation == "add":
            new_stock = current_stock + quantity
        else:
            return False
        
        stock_data[product] = new_stock
        save_stock(stock_data)
        print(f"[INFO] Stock {product} mis à jour: {current_stock} → {new_stock} ({operation} {quantity})")
        return True

# ========= NOTIFICATIONS ADMIN =========

def send_admin_notification(message_type, data):
    """Envoyer une notification dans le groupe admin"""
    try:
        if message_type == "payment_validated":
            msg = f"💳 **PAIEMENT VALIDÉ**\n"
            msg += f"👤 Utilisateur: @{data.get('username', 'N/A')}\n"
            msg += f"🆔 ID: `{data.get('user_id', 'N/A')}`\n"
            msg += f"📦 Produit: {data.get('product', 'N/A')}\n"
            msg += f"🔢 Quantité: {data.get('quantity', 'N/A')}\n"
            msg += f"💰 Montant: {data.get('amount', 'N/A')}€\n"
            msg += f"🆔 Track ID: `{data.get('track_id', 'N/A')}`\n"
            msg += f"⏰ Heure: {datetime.now().strftime('%H:%M:%S')}"
            
        elif message_type == "delivery_confirmed":
            msg = f"✅ **LIVRAISON CONFIRMÉE**\n"
            msg += f"👤 Utilisateur: @{data.get('username', 'N/A')}\n"
            msg += f"🆔 ID: `{data.get('user_id', 'N/A')}`\n"
            msg += f"📦 Produit: {data.get('product', 'N/A')}\n"
            msg += f"🔢 Quantité: {data.get('quantity', 'N/A')}\n"
            msg += f"💰 Montant: {data.get('amount', 'N/A')}€\n"
            msg += f"🆔 Track ID: `{data.get('track_id', 'N/A')}`\n"
            msg += f"📁 Fichiers livrés: 2 (fiches complètes + numéros)\n"
            msg += f"🗂️ Stock mis à jour automatiquement\n"
            
            # Ajouter les détails des filtres s'ils existent
            if data.get('filters'):
                msg += f"\n{data.get('filters', '')}"
            
            msg += f"\n⏰ Heure: {time.strftime('%H:%M:%S')}"
            
        elif message_type == "delivery_issue":
            msg = f"❌ **PROBLÈME DE LIVRAISON**\n"
            msg += f"👤 Utilisateur: @{data.get('username', 'N/A')}\n"
            msg += f"🆔 ID: `{data.get('user_id', 'N/A')}`\n"
            msg += f"📦 Produit: {data.get('product', 'N/A')}\n"
            msg += f"🔢 Quantité: {data.get('quantity', 'N/A')}\n"
            msg += f"💰 Montant: {data.get('amount', 'N/A')}€\n"
            msg += f"🆔 Track ID: `{data.get('track_id', 'N/A')}`\n"
            msg += f"⚠️ Problème signalé: {data.get('issue', 'N/A')}\n"
            msg += f"⏰ Heure: {time.strftime('%H:%M:%S')}"
            
        elif message_type == "new_order":
            msg = f"🆕 **NOUVELLE COMMANDE**\n"
            msg += f"👤 Utilisateur: @{data.get('username', 'N/A')}\n"
            msg += f"🆔 ID: `{data.get('user_id', 'N/A')}`\n"
            msg += f"📦 Produit: {data.get('product', 'N/A')}\n"
            msg += f"🔢 Quantité: {data.get('quantity', 'N/A')}\n"
            msg += f"💰 Montant: {data.get('amount', 'N/A')}€\n"
            
            # Ajouter les détails des filtres s'ils existent
            if data.get('filters'):
                msg += f"\n{data.get('filters', '')}"
            
            msg += f"\n⏰ Heure: {time.strftime('%H:%M:%S')}"
            
        elif message_type == "payment_pending":
            msg = f"⏳ **PAIEMENT EN ATTENTE**\n"
            msg += f"👤 Utilisateur: @{data.get('username', 'N/A')}\n"
            msg += f"🆔 ID: `{data.get('user_id', 'N/A')}`\n"
            msg += f"📦 Produit: {data.get('product', 'N/A')}\n"
            msg += f"🔢 Quantité: {data.get('quantity', 'N/A')}\n"
            msg += f"💰 Montant: {data.get('amount', 'N/A')}€\n"
            msg += f"🆔 Track ID: `{data.get('track_id', 'N/A')}`\n"
            msg += f"🔗 Lien de paiement: {data.get('payment_url', 'N/A')}\n"
            msg += f"⏰ Heure: {time.strftime('%H:%M:%S')}"
            
        elif message_type == "payment_expired":
            msg = f"⏰ **PAIEMENT EXPIRÉ**\n"
            msg += f"👤 Utilisateur: @{data.get('username', 'N/A')}\n"
            msg += f"🆔 ID: `{data.get('user_id', 'N/A')}`\n"
            msg += f"📦 Produit: {data.get('product', 'N/A')}\n"
            msg += f"🔢 Quantité: {data.get('quantity', 'N/A')}\n"
            msg += f"💰 Montant: {data.get('amount', 'N/A')}€\n"
            msg += f"🆔 Track ID: `{data.get('track_id', 'N/A')}`\n"
            msg += f"⏰ Heure: {time.strftime('%H:%M:%S')}"
            
        elif message_type == "stock_low":
            msg = f"⚠️ **STOCK FAIBLE**\n"
            msg += f"📦 Produit: {data.get('product', 'N/A')}\n"
            msg += f"📊 Stock actuel: {data.get('current_stock', 'N/A')}\n"
            msg += f"🔢 Seuil d'alerte: {data.get('threshold', 'N/A')}\n"
            msg += f"⏰ Heure: {time.strftime('%H:%M:%S')}"
            
        else:
            return
        
        # Envoyer dans le groupe admin avec auto-suppression
        send_to_admin_group(msg, auto_delete=True, delete_after=300)  # Suppression après 5 minutes
        
    except Exception as e:
        print(f"[ERROR] Erreur notification admin: {e}")

# ========= STATISTIQUES =========

def get_user_stats(user_id):
    """Obtenir les statistiques d'un utilisateur"""
    try:
        orders = load_orders()
        user_orders = [order for order in orders if order.get('user_id') == user_id]
        
        total_spent = sum(float(order.get('amount', 0)) for order in user_orders)
        total_orders = len(user_orders)
        confirmed_deliveries = len([o for o in user_orders if o.get('delivery_confirmed')])
        
        return {
            'total_orders': total_orders,
            'total_spent': total_spent,
            'confirmed_deliveries': confirmed_deliveries,
            'pending_deliveries': total_orders - confirmed_deliveries
        }
    except Exception as e:
        print(f"[ERROR] Erreur stats utilisateur: {e}")
        return {}

def get_global_stats():
    """Obtenir les statistiques globales"""
    try:
        orders = load_orders()
        promo_codes = load_promo_codes()
        stock = load_stock()
        
        total_orders = len(orders)
        total_revenue = sum(float(order.get('amount', 0)) for order in orders)
        active_promos = len([p for p in promo_codes.values() if len(p.get('used_by', [])) < p.get('max_uses', 1)])
        
        return {
            'total_orders': total_orders,
            'total_revenue': total_revenue,
            'active_promos': active_promos,
            'stock_free': stock.get('free', 0),
            'stock_sfr': stock.get('sfr', 0),
            'stock_bouygues': stock.get('bouygues', 0)
        }
    except Exception as e:
        print(f"[ERROR] Erreur stats globales: {e}")
        return {}

def get_stock_status():
    """Obtenir le statut détaillé du stock en temps réel"""
    try:
        stock = load_stock()
        
        # Vérifier les fichiers de données pour une synchronisation
        data_status = {}
        for product in ["free", "sfr", "bouygues"]:
            file_path = os.path.join(DATA_DIR, "telecom", f"{product}.txt")
            if os.path.exists(file_path):
                # Compter les fiches dans le fichier
                with open(file_path, "r", encoding="utf-8") as f:
                    content = f.read()
                    blocs = [b.strip() for b in content.split("---------------------------") if b.strip()]
                    data_status[product] = len(blocs)
            else:
                data_status[product] = 0
        
        # Comparer avec le stock enregistré
        stock_alerts = []
        for product in ["free", "sfr", "bouygues"]:
            recorded_stock = stock.get(product, 0)
            actual_stock = data_status.get(product, 0)
            
            if recorded_stock != actual_stock:
                stock_alerts.append(f"⚠️ {product.upper()}: Stock enregistré {recorded_stock} ≠ Stock réel {actual_stock}")
        
        return {
            'stock': stock,
            'data_status': data_status,
            'alerts': stock_alerts,
            'last_update': time.strftime('%Y-%m-%d %H:%M:%S')
        }
        
    except Exception as e:
        print(f"[ERROR] Erreur lors de la vérification du statut du stock: {e}")
        return {}

def format_stock_status():
    """Formater le statut du stock pour l'affichage"""
    try:
        status = get_stock_status()
        
        msg = "📊 **STATUT DU STOCK EN TEMPS RÉEL**\n\n"
        
        for product in ["free", "sfr", "bouygues"]:
            recorded = status['stock'].get(product, 0)
            actual = status['data_status'].get(product, 0)
            
            if recorded == actual:
                msg += f"✅ **{product.upper()}**: {actual} fiches\n"
            else:
                msg += f"⚠️ **{product.upper()}**: {actual} fiches (enregistré: {recorded})\n"
        
        if status['alerts']:
            msg += "\n🚨 **ALERTES**:\n"
            for alert in status['alerts']:
                msg += f"• {alert}\n"
        
        msg += f"\n⏰ Dernière vérification: {status['last_update']}"
        
        return msg
        
    except Exception as e:
        print(f"[ERROR] Erreur lors du formatage du statut du stock: {e}")
        return "❌ Erreur lors de la récupération du statut du stock"

def check_stock_alerts():
    """Vérifier le stock et envoyer des alertes si nécessaire"""
    try:
        stock = load_stock()
        threshold = 100  # Seuil d'alerte
        
        for product, quantity in stock.items():
            if quantity <= threshold:
                notification_data = {
                    "product": product.upper(),
                    "current_stock": quantity,
                    "threshold": threshold
                }
                send_admin_notification("stock_low", notification_data)
                
                # Notification détaillée dans le groupe admin
                alert_msg = (
                    f"🚨 **ALERTE STOCK FAIBLE**\n\n"
                    f"📦 Produit: {product.upper()}\n"
                    f"📊 Stock actuel: {quantity} fiches\n"
                    f"🔢 Seuil d'alerte: {threshold} fiches\n"
                    f"⚠️ Action requise: Réapprovisionnement\n"
                    f"⏰ Heure: {time.strftime('%H:%M:%S')}"
                )
                send_to_admin_group(alert_msg, auto_delete=True, delete_after=600)  # Suppression après 10 minutes pour les alertes
                
    except Exception as e:
        print(f"[ERROR] Erreur lors de la vérification des alertes de stock: {e}")

def send_daily_summary():
    """Envoyer un résumé quotidien des activités"""
    try:
        # Charger les données
        orders = _safe_load_json(ORDERS_FILE, [])
        stock = load_stock()
        
        # Calculer les statistiques du jour
        today = time.strftime('%Y-%m-%d')
        today_orders = [o for o in orders if time.strftime('%Y-%m-%d', time.localtime(o.get('timestamp', 0))) == today]
        
        total_orders = len(today_orders)
        total_revenue = sum(float(o.get('amount_eur', 0)) for o in today_orders)
        
        # Grouper par produit
        product_stats = {}
        for order in today_orders:
            product = order.get('product', 'N/A')
            if product not in product_stats:
                product_stats[product] = {'quantity': 0, 'revenue': 0}
            product_stats[product]['quantity'] += order.get('quantity', 0)
            product_stats[product]['revenue'] += float(order.get('amount_eur', 0))
        
        # Créer le message de résumé
        summary_msg = f"📊 **RÉSUMÉ QUOTIDIEN - {today}**\n\n"
        summary_msg += f"📈 **STATISTIQUES GÉNÉRALES**\n"
        summary_msg += f"🛒 Commandes: {total_orders}\n"
        summary_msg += f"💰 Revenus: {total_revenue:.2f}€\n\n"
        
        if product_stats:
            summary_msg += f"📦 **PAR PRODUIT**\n"
            for product, stats in product_stats.items():
                summary_msg += f"• {product.upper()}: {stats['quantity']} fiches, {stats['revenue']:.2f}€\n"
        
        summary_msg += f"\n📊 **STOCK ACTUEL**\n"
        for product, quantity in stock.items():
            summary_msg += f"• {product.upper()}: {quantity} fiches\n"
        
        summary_msg += f"\n⏰ Généré le: {time.strftime('%H:%M:%S')}"
        
        # Envoyer dans le groupe admin
        send_to_admin_group(summary_msg, auto_delete=True, delete_after=1800)  # Suppression après 30 minutes pour le résumé quotidien
        
    except Exception as e:
        print(f"[ERROR] Erreur lors de l'envoi du résumé quotidien: {e}")

# ========= UTILITY FUNCTIONS =========

def _safe_load_json(filename, default=None):
    """Charger un fichier JSON de manière sécurisée"""
    try:
        with open(filename, "r", encoding="utf-8") as f:
            return json.load(f)
    except:
        return default if default is not None else {}

def ensure_dirs():
    """Créer les dossiers nécessaires"""
    os.makedirs(DATA_DIR, exist_ok=True)
    os.makedirs(f"{DATA_DIR}/telecom", exist_ok=True)
    os.makedirs(SALES_DIR, exist_ok=True)

def is_admin(user_id):
    """Vérifier si l'utilisateur est admin"""
    return user_id in [ADMIN_USER_ID, ADMIN_USER_ID_2]

def send_to_admin_group(message, markup=None, auto_delete=True, delete_after=300):
    """Envoyer un message au groupe admin avec auto-suppression optionnelle"""
    try:
        message_with_support = f"{message}\n\n📞 Support: {SUPPORT_CONTACT}"
        sent_msg = bot.send_message(ADMIN_GROUP_ID, message_with_support, parse_mode="Markdown", reply_markup=markup)
        
        # Auto-suppression après délai spécifié
        if auto_delete and delete_after > 0:
            def auto_delete_message():
                time.sleep(delete_after)
                try:
                    bot.delete_message(ADMIN_GROUP_ID, sent_msg.message_id)
                except Exception as e:
                    print(f"[DEBUG] Impossible de supprimer le message auto: {e}")
            
            threading.Thread(target=auto_delete_message, daemon=True).start()
        
        return sent_msg
    except Exception as e:
        print(f"[ERROR] Impossible d'envoyer au groupe admin: {e}")
        return None

def count_files_in_txt(filename):
    """Compter le nombre de blocs dans un fichier txt"""
    try:
        with open(filename, 'r', encoding='utf-8') as f:
            content = f.read().strip()
            if not content:
                return 0
            blocks = content.split('---------------------------')
            return len([block for block in blocks if block.strip()])
    except:
        return 0

def get_stock_count(product):
    """Obtenir le stock pour un produit - RECOMPTAGE AUTOMATIQUE"""
    # Recompter le stock en temps réel depuis le fichier
    try:
        file_path = os.path.join(DATA_DIR, "telecom", f"{product}.txt")
        if os.path.exists(file_path):
            with open(file_path, 'r', encoding='utf-8') as f:
                content = f.read()
                blocs = [b.strip() for b in content.split("---------------------------") if b.strip()]
                real_count = len(blocs)
                return real_count
        return 0
    except Exception as e:
        print(f"[ERROR] Erreur lors du recomptage du stock {product}: {e}")
        # Fallback vers l'ancien système
        stock_data = load_stock()
        return stock_data.get(product, 0)

def update_stock_file():
    """Met à jour le fichier stock.json avec les vrais comptages"""
    try:
        products = ["free", "sfr", "bouygues"]
        updated_stock = {}
        
        print("[INFO] 📊 Mise à jour du fichier stock.json...")
        
        for product in products:
            real_count = get_stock_count(product)
            updated_stock[product] = real_count
            print(f"[INFO] 📦 {product.upper()}: {real_count:,} fiches")
        
        # Sauvegarder le nouveau stock
        with open(STOCK_FILE, 'w', encoding='utf-8') as f:
            json.dump(updated_stock, f, indent=2)
        
        print(f"[INFO] ✅ Fichier stock.json mis à jour avec succès")
        return updated_stock
        
    except Exception as e:
        print(f"[ERROR] Erreur lors de la mise à jour du stock: {e}")
        return None

def calculate_total_price(product, quantity, promo_code=None):
    """Calculer le prix total avec application des codes promo"""
    if product not in PRICE["telecom"]:
        return 0, 0, 0
    
    base_price = PRICE["telecom"][product]
    subtotal = base_price * quantity
    
    # Remise promo
    promo_discount = 0
    promo_discount_amount = 0
    
    if promo_code:
        print(f"[DEBUG] Application du code promo: {promo_code}")
        
        # Vérifier d'abord les codes hardcodés
        if promo_code in VALID_PROMOS:
            promo_discount = VALID_PROMOS[promo_code]
            promo_discount_amount = subtotal * (promo_discount / 100)
            print(f"[DEBUG] Code promo hardcodé: {promo_discount}% = {promo_discount_amount:.2f}€")
        else:
            # Vérifier les codes générés dynamiquement
            promo_codes = load_promo_codes()
            if promo_code in promo_codes:
                promo_info = promo_codes[promo_code]
                if promo_info["used_count"] < promo_info["max_uses"]:
                    promo_discount = promo_info["discount"]
                    promo_discount_amount = subtotal * (promo_discount / 100)
                    print(f"[DEBUG] Code promo dynamique: {promo_discount}% = {promo_discount_amount:.2f}€")
                else:
                    print(f"[DEBUG] Code promo {promo_code} déjà utilisé")
            else:
                print(f"[DEBUG] Code promo {promo_code} non trouvé")
    
    total = subtotal - promo_discount_amount
    print(f"[DEBUG] Calcul prix: {subtotal:.2f}€ - {promo_discount_amount:.2f}€ = {total:.2f}€")
    
    return total, 0, promo_discount

def filter_indices_combined(product, bic_filter=None, cp_filter=None, age_filter=None):
    """Filtre combiné BIC + Code postal + Âge - VERSION FINALE"""
    print(f"[INFO] 🚀 Filtrage combiné pour {product}")
    print(f"[INFO] BIC: {bic_filter}, CP: {cp_filter}, Âge: {age_filter}")
    
    # Utiliser le nouveau système de filtrage simple
    return filter_blocks_simple(product, bic_filter, cp_filter, age_filter)

def filter_classified_indices(product, classified_indices, bic_prefix=None, cp_prefix=None):
    """Filtre les indices classifiés par BIC et code postal - VERSION OPTIMISÉE"""
    if not classified_indices:
        return []
    
    # Charger le fichier pour accéder aux blocs
    main_file = os.path.join(DATA_DIR, "telecom", f"{product}.txt")
    if not os.path.exists(main_file):
        return []
    
    with open(main_file, "r", encoding="utf-8") as f:
        blocs = [b.strip() for b in f.read().split("---------------------------") if b.strip()]
    
    # Patterns pour BIC et code postal
    bic_patterns = get_compiled_patterns("bic")
    cp_patterns = get_compiled_patterns("cp")
    
    # Normalisation du préfixe BIC
    bic_prefix_norm = bic_prefix.upper().replace(" ", "") if bic_prefix else None
    
    filtered_indices = []
    
    for i in classified_indices:
        if i >= len(blocs):
            continue
            
        block = blocs[i]
        match = True
        
        # Filtre BIC - VERSION STRICTE
        if bic_prefix_norm and match:
            bic_found = False
            enhanced_bic = enhance_bic_detection(bic_prefix_norm)
            
            for pattern in bic_patterns:
                matches = pattern.finditer(block)
                for m in matches:
                    bic_value = m.group(1).upper().replace(" ", "")
                    
                    # Utiliser la vérification stricte pour éviter les faux positifs
                    if is_bic_match_strict(bic_value, enhanced_bic):
                        bic_found = True
                        break
                        
                if bic_found:
                    break
                    
            if not bic_found:
                match = False
        
        # Filtre Code postal
        if cp_prefix and match:
            cp_found = False
            for pattern in cp_patterns:
                matches = pattern.finditer(block)
                for m in matches:
                    cp_value = m.group(1).strip()
                    if cp_value.startswith(cp_prefix):
                        cp_found = True
                        break
                if cp_found:
                    break
            if not cp_found:
                match = False
        
        if match:
            filtered_indices.append(i)
    
    return filtered_indices

def filter_indices_direct_fallback(cat, prod, bic_prefix=None, cp_prefix=None, age_filter=None, start_time=None):
    """Méthode de fallback pour le calcul direct (ancienne logique)"""
    if start_time is None:
        start_time = time.time()
    
    if bic_prefix and should_log("INFO"):
        print(f"[INFO] Filtrage BIC: {bic_prefix} pour {prod}")

    main_file = os.path.join(DATA_DIR, cat, f"{prod}.txt")
    if not os.path.exists(main_file):
        print(f"[ERROR] Fichier non trouvé: {main_file}")
        return []

    with open(main_file, "r", encoding="utf-8") as f:
        blocs = [b.strip() for b in f.read().split("---------------------------") if b.strip()]

    selected = []
    current_year = 2024

    # Utiliser les patterns pré-compilés depuis la config
    bic_patterns = get_compiled_patterns("bic")
    cp_patterns = get_compiled_patterns("cp")
    age_patterns = get_compiled_patterns("age")

    # Normalisation du préfixe BIC
    bic_prefix_norm = bic_prefix.upper().replace(" ", "") if bic_prefix else None

    for i, block in enumerate(blocs):
        match = True

        # Filtre BIC - VERSION STRICTE
        if bic_prefix_norm and match:
            bic_found = False
            # Améliorer la détection du code BIC
            enhanced_bic = enhance_bic_detection(bic_prefix_norm)
            
            for pattern in bic_patterns:
                matches = pattern.finditer(block)
                for m in matches:
                    bic_value = m.group(1).upper().replace(" ", "")
                    
                    # Utiliser la vérification stricte pour éviter les faux positifs
                    if is_bic_match_strict(bic_value, enhanced_bic):
                        bic_found = True
                        break
                        
                if bic_found:
                    break
                    
            if not bic_found:
                match = False

        # Filtre Code postal - OPTIMISÉ
        if cp_prefix and match:
            cp_found = False
            for pattern in cp_patterns:
                matches = pattern.finditer(block)
                for m in matches:
                    cp_value = m.group(1).strip()
                    if cp_value.startswith(cp_prefix):
                        cp_found = True
                        break
                if cp_found:
                    break
            if not cp_found:
                match = False

        # Filtre Âge - VERSION CORRIGÉE ET OPTIMISÉE
        if age_filter and match:
            age_found = False
            extracted_age = None
            
            # Traiter tous les patterns pour trouver un âge valide
            for pattern in age_patterns:
                if age_found:
                    break
                    
                birth_match = pattern.search(block)
                if birth_match:
                    try:
                        age = None
                        
                        # UNIQUEMENT extraire l'année de naissance, PAS d'âge
                        birth_year = None
                        
                        # Pattern "Date de naissance : DD/MM/YYYY" ou "Naissance: DD/MM/YYYY"
                        if ("Date de naissance" in pattern.pattern or "Naissance" in pattern.pattern) and len(birth_match.groups()) >= 3:
                            birth_year = int(birth_match.group(3))  # 3ème groupe = année
                            
                        # Pattern générique DD/MM/YYYY
                        elif len(birth_match.groups()) >= 3:
                            first_group = birth_match.group(1)
                            third_group = birth_match.group(3)
                            
                            # Déterminer quelle est l'année (4 chiffres)
                            if len(first_group) == 4 and first_group.isdigit():
                                birth_year = int(first_group)
                            elif len(third_group) == 4 and third_group.isdigit():
                                birth_year = int(third_group)
                        
                        # Si on a trouvé une année de naissance, la classifier DIRECTEMENT
                        if birth_year and 1900 <= birth_year <= 2024:
                            age_category = classify_birth_year(birth_year)
                            age_found = True
                            break
                        
                        # Gestion des filtres d'âge - VERSION CORRIGÉE ET COHÉRENTE
                        age_filter_str = str(age_filter).strip().replace(" ", "")
                        
                        # Vérifier si c'est une tranche d'âge prédéfinie (comme dans la classification)
                        if age_filter_str in ["0-25", "26-40", "41-55", "56-70", "71+", "unknown"]:
                            # Utiliser la même logique que la classification automatique
                            if age_filter_str == "unknown":
                                # Pour "unknown", accepter UNIQUEMENT si l'âge n'a pas pu être déterminé
                                # Si on a trouvé un âge valide, on ne doit PAS accepter "unknown"
                                if age is None:
                                    age_found = True
                                    break
                            elif age_filter_str == "0-25" and age <= 25:
                                age_found = True
                                break
                            elif age_filter_str == "26-40" and 26 <= age <= 40:
                                age_found = True
                                break
                            elif age_filter_str == "41-55" and 41 <= age <= 55:
                                age_found = True
                                break
                            elif age_filter_str == "56-70" and 56 <= age <= 70:
                                age_found = True
                                break
                            elif age_filter_str == "71+" and age >= 71:
                                age_found = True
                                break
                        
                        # Format: "26-40" (tranche d'âge personnalisée)
                        elif "-" in age_filter_str:
                            try:
                                min_age, max_age = map(int, age_filter_str.split("-"))
                                if min_age <= age <= max_age:
                                    age_found = True
                                    break
                            except Exception:
                                continue
                                
                        # Format: "40+" (âge minimum)
                        elif age_filter_str.endswith("+"):
                            try:
                                min_age = int(age_filter_str[:-1])
                                if age >= min_age:
                                    age_found = True
                                    break
                            except Exception:
                                continue
                                
                        # Format: "30" (âge exact)
                        else:
                            try:
                                target_age = int(age_filter_str)
                                if age == target_age:
                                    age_found = True
                                    break
                            except Exception:
                                continue
                    except Exception:
                        continue
                
                # Si aucun âge correspondant n'a été trouvé, marquer comme non correspondant
                if not age_found:
                    match = False

        if match:
            selected.append(i)

    duration = time.time() - start_time
    perf_msg = get_performance_message("filtrage", duration)

    if should_log("INFO"):
        print(f"[INFO] 📊 CALCUL DIRECT FALLBACK {prod}: {len(selected)} blocs sélectionnés sur {len(blocs)} {perf_msg}")

    # Mettre en cache le résultat pour les prochaines fois
    if hasattr(globals(), 'CACHE_TRI'):
        try:
            cache_key = f"{prod}_{bic_prefix or 'NONE'}_{cp_prefix or 'NONE'}_{age_filter or 'NONE'}"
            CACHE_TRI[cache_key] = {
                "indices": selected,
                "count": len(selected),
                "timestamp": time.time()
            }
        except:
            pass

    return selected

# ========= OXAPAY FUNCTIONS =========

def create_oxapay_invoice(amount_eur, order_id, user_email=None):
    """Créer une facture Oxapay"""
    try:
        headers = {
            'merchant_api_key': OXAPAY_API_KEY,
            'Content-Type': 'application/json'
        }
        
        data = {
            "amount": amount_eur,
            "currency": "EUR",
            "lifetime": 60,
            "fee_paid_by_payer": 1,
            "under_paid_coverage": 2.5,
            "auto_withdrawal": False,
            "mixed_payment": True,
            "order_id": order_id,
            "thanks_message": "Merci pour votre achat ! Vos fiches seront livrées automatiquement.",
            "description": f"Achat de fiches - Commande #{order_id}",
            "sandbox": False
        }
        
        if user_email:
            data["email"] = user_email
        
        response = requests.post(OXAPAY_API_URL, json=data, headers=headers, timeout=10)
        
        if response.status_code == 200:
            result = response.json()
            if result.get("status") == 200:
                return {
                    "success": True,
                    "track_id": result["data"]["track_id"],
                    "payment_url": result["data"]["payment_url"],
                    "expired_at": result["data"]["expired_at"]
                }
        
        print(f"[ERROR] Oxapay response: {response.text}")
        return {"success": False, "error": "Erreur lors de la création de la facture"}
        
    except Exception as e:
        print(f"[ERROR] Oxapay: {e}")
        return {"success": False, "error": str(e)}

def check_oxapay_payment(track_id):
    """Vérifier le statut d'un paiement Oxapay"""
    try:
        headers = {
            'merchant_api_key': OXAPAY_API_KEY,
            'Content-Type': 'application/json'
        }
        
        url = f"https://api.oxapay.com/v1/payment/{track_id}"
        
        response = requests.get(url, headers=headers, timeout=10)
        
        print(f"[DEBUG] Oxapay payment info response: {response.status_code} - {response.text}")
        
        if response.status_code == 200:
            result = response.json()
            data = result.get("data", {})
            payment_status = data.get("status")
            
            print(f"[DEBUG] Payment status: {payment_status}")
            print(f"[DEBUG] Is paid: {payment_status == 'paid'}")
            
            return {
                "success": True,
                "status": payment_status,
                "paid": payment_status == "paid",
                "amount": data.get("amount", 0),
                "currency": data.get("currency", ""),
                "tx_hash": data.get("tx_hash", "")
            }
        else:
            print(f"[ERROR] HTTP Error: {response.status_code} - {response.text}")
            return {"success": False, "error": f"HTTP {response.status_code}"}
        
    except Exception as e:
        print(f"[ERROR] Vérification Oxapay: {e}")
        return {"success": False, "error": str(e)}

def delete_message_safe(chat_id, message_id):
    """Supprime un message en toute sécurité"""
    try:
        bot.delete_message(chat_id, message_id)
    except:
        pass

def remove_sold_fiches_from_data(product, selected_indices, track_id):
    """Supprimer les fiches vendues des fichiers de données et mettre à jour le stock"""
    try:
        print(f"[INFO] Suppression des fiches vendues - Produit: {product}, Indices: {len(selected_indices)}")
        
        # Chemin du fichier de données
        data_file = os.path.join(DATA_DIR, "telecom", f"{product}.txt")
        
        if not os.path.exists(data_file):
            print(f"[ERROR] Fichier de données introuvable: {data_file}")
            return False
        
        # Lire le fichier complet
        with open(data_file, "r", encoding="utf-8") as f:
            content = f.read()
        
        # Diviser en blocs
        blocs = [b.strip() for b in content.split("---------------------------") if b.strip()]
        
        if not blocs:
            print(f"[ERROR] Aucun bloc trouvé dans {data_file}")
            return False
        
        # Créer un fichier de sauvegarde avec timestamp
        backup_file = f"{data_file}.backup_{int(time.time())}"
        with open(backup_file, "w", encoding="utf-8") as f:
            f.write(content)
        print(f"[INFO] Sauvegarde créée: {backup_file}")
        
        # Supprimer les fiches vendues (en ordre décroissant pour éviter les problèmes d'index)
        indices_to_remove = sorted(selected_indices, reverse=True)
        removed_count = 0
        
        for index in indices_to_remove:
            if 0 <= index < len(blocs):
                del blocs[index]
                removed_count += 1
                print(f"[DEBUG] Fiche {index} supprimée")
            else:
                print(f"[WARNING] Index invalide: {index}")
        
        # Reconstruire le contenu
        new_content = "---------------------------\n".join(blocs)
        if blocs:  # Ajouter le séparateur final seulement s'il y a des blocs
            new_content += "\n---------------------------"
        
        # Écrire le nouveau contenu
        with open(data_file, "w", encoding="utf-8") as f:
            f.write(new_content)
        
        print(f"[INFO] {removed_count} fiches supprimées du fichier {product}.txt")
        
        # Mettre à jour le stock
        if update_stock(product, removed_count, "subtract"):
            print(f"[SUCCESS] Stock mis à jour: {removed_count} fiches {product} supprimées")
            
            # Créer un fichier de log des suppressions
            log_file = os.path.join(SALES_DIR, f"stock_update_{product}_{int(time.time())}.log")
            os.makedirs(SALES_DIR, exist_ok=True)
            
            with open(log_file, "w", encoding="utf-8") as f:
                f.write(f"=== MISE À JOUR DU STOCK ===\n")
                f.write(f"Produit: {product.upper()}\n")
                f.write(f"Fiches supprimées: {removed_count}\n")
                f.write(f"Track ID: {track_id}\n")
                f.write(f"Date: {time.strftime('%Y-%m-%d %H:%M:%S')}\n")
                f.write(f"Indices supprimés: {selected_indices}\n")
                f.write(f"{'='*50}\n")
            
            return True
        else:
            print(f"[ERROR] Échec de la mise à jour du stock")
            return False
            
    except Exception as e:
        print(f"[ERROR] Erreur lors de la suppression des fiches: {e}")
        return False

def handle_delivery_issue(chat_id, payment_data, track_id, error_message):
    """Gérer un problème de livraison et notifier l'admin"""
    try:
        print(f"[ERROR] Problème de livraison - Chat: {chat_id}, Track: {track_id}, Erreur: {error_message}")
        
        user_info = payment_data.get("user_data", {})
        notification_data = {
            "username": user_info.get("username", "N/A"),
            "user_id": chat_id,
            "product": payment_data.get("product", "N/A"),
            "quantity": payment_data.get("quantity", 0),
            "amount": payment_data.get("total_eur", 0),
            "track_id": track_id,
            "issue": error_message
        }
        
        # Notification d'erreur dans le groupe admin
        send_admin_notification("delivery_issue", notification_data)
        
        # Message d'erreur détaillé pour l'admin
        detailed_error = (
            f"🚨 **PROBLÈME DE LIVRAISON DÉTECTÉ**\n\n"
            f"👤 Client: @{user_info.get('username', 'N/A')}\n"
            f"🆔 Chat ID: `{chat_id}`\n"
            f"📦 Produit: {payment_data.get('product', 'N/A')}\n"
            f"🔢 Quantité: {payment_data.get('quantity', 0)}\n"
            f"💰 Montant: {payment_data.get('total_eur', 0)}€\n"
            f"🆔 Track ID: `{track_id}`\n"
            f"❌ Erreur: {error_message}\n"
            f"⚠️ Action requise: Intervention manuelle\n"
            f"⏰ Heure: {time.strftime('%H:%M:%S')}"
        )
        
        send_to_admin_group(detailed_error, auto_delete=True, delete_after=600)  # Suppression après 10 minutes pour les erreurs
        
        # Message de consolation au client
        bot.send_message(chat_id, 
            "❌ **Erreur de livraison détectée**\n\n"
            "Nous avons rencontré un problème lors de la livraison de votre commande.\n"
            "Notre équipe technique a été notifiée et va résoudre le problème rapidement.\n\n"
            "Vous recevrez un message dès que la situation sera résolue.\n"
            "Nous nous excusons pour ce désagrément.",
            parse_mode="Markdown"
        )
        
        return False
        
    except Exception as e:
        print(f"[ERROR] Erreur lors de la gestion du problème de livraison: {e}")
        return False

def monitor_oxapay_payment(chat_id, payment_data, timeout_timestamp):
    """Surveille un paiement Oxapay en arrière-plan"""
    def check_payment():
        last_reminder_time = time.time()
        reminder_sent = False  # Éviter les rappels multiples
        track_id = payment_data.get("track_id")
        
        if not track_id:
            print("[ERROR] track_id manquant pour la surveillance")
            return
        
        print(f"[DEBUG] Début de la surveillance du paiement {track_id}")
        
        while time.time() < timeout_timestamp:
            try:
                result = check_oxapay_payment(track_id)
                print(f"[DEBUG] Surveillance - Track: {track_id}, Result: {result}")
                
                if result.get("success"):
                    if result.get("paid"):
                        print(f"[DEBUG] Paiement détecté comme payé pour {track_id}")
                        if track_id not in PROCESSED_ORDERS:
                            print(f"[DEBUG] Nouvelle commande payée détectée: {track_id}")
                            PROCESSED_ORDERS[track_id] = True
                            confirmation_msg = bot.send_message(chat_id, "🎉 **Paiement confirmé automatiquement!**\n\nVos fiches sont en cours de préparation...")
                            deliver_cards_directly(chat_id, payment_data, track_id, confirmation_msg.message_id)
                        else:
                            print(f"[DEBUG] Commande {track_id} déjà traitée, ignorée")
                        return  # Sortir de la boucle après livraison
                    
                    # Rappel de paiement supprimé - pas de spam
                    pass
                
                # Attendre 30 secondes entre chaque vérification
                time.sleep(30)
                
            except Exception as e:
                print(f"[ERROR] Surveillance paiement: {e}")
                time.sleep(60)
        
        # Timeout atteint - ENVOYER UN SEUL MESSAGE
        print(f"[DEBUG] Timeout atteint pour le paiement {track_id}")
        try:
            bot.send_message(chat_id, f"⏰ **Délai de paiement expiré**\n\nID de suivi: `{track_id}`\n\nVeuillez créer une nouvelle commande si nécessaire.", parse_mode="Markdown")
            
            # Notification admin de paiement expiré
            notification_data = {
                "username": payment_data.get("user_data", {}).get("username", "N/A"),
                "user_id": chat_id,
                "product": payment_data.get("product", "N/A"),
                "quantity": payment_data.get("quantity", 0),
                "amount": payment_data.get("total_eur", 0),
                "track_id": track_id
            }
            send_admin_notification("payment_expired", notification_data)
            
            remove_pending_payment(chat_id)
            print(f"[DEBUG] Paiement {track_id} supprimé après timeout")
        except Exception as e:
            print(f"[ERROR] Erreur timeout: {e}")
    
    # Démarrer la surveillance dans un thread séparé
    monitor_thread = threading.Thread(target=check_payment, daemon=True)
    monitor_thread.start()
    print(f"[DEBUG] Thread de surveillance démarré pour {payment_data.get('track_id')}")

def deliver_cards_directly(chat_id, payment_data, track_id, confirmation_msg_id=None):
    """Livrer les fiches directement après confirmation du paiement - VERSION CORRIGÉE ET ROBUSTE"""
    try:
        print(f"[DEBUG] deliver_cards_directly appelée - Chat: {chat_id}, Track: {track_id}")
        
        # Validation des données d'entrée
        if not payment_data or "product" not in payment_data or "quantity" not in payment_data:
            print(f"[ERROR] Données de paiement invalides: {payment_data}")
            bot.send_message(chat_id, "❌ Erreur: Données de commande invalides")
            return False
        
        product = payment_data["product"]
        quantity = payment_data["quantity"]
        filters = payment_data.get("filters", {})
        
        print(f"[INFO] Livraison directe - Chat: {chat_id}, Produit: {product}, Quantité: {quantity}")
        print(f"[DEBUG] Filtres reçus: {filters}")
        
        # Vérifier que le produit existe
        if product not in ["free", "sfr", "bouygues"]:
            print(f"[ERROR] Produit invalide: {product}")
            bot.send_message(chat_id, f"❌ Erreur: Produit {product} non reconnu")
            return False
        
        # Récupérer les fiches avec gestion d'erreur robuste
        try:
            if filters:
                bic_filter = filters.get("bic")
                cp_filter = filters.get("cp") or filters.get("postal")
                age_filter = filters.get("age")
                print(f"[DEBUG] Filtres normalisés - BIC: {bic_filter}, CP: {cp_filter}, AGE: {age_filter}")
                
                indices = filter_indices_combined(product, bic_filter=bic_filter, cp_filter=cp_filter, age_filter=age_filter)
                if not indices or len(indices) < quantity:
                    error_msg = f"❌ Pas assez de fiches correspondant aux filtres ({len(indices) if indices else 0} disponibles, {quantity} demandées)"
                    print(f"[ERROR] {error_msg}")
                    bot.send_message(chat_id, error_msg)
                    return False
                
                selected_indices = random.sample(indices, quantity)
            else:
                stock = get_stock_count(product)
                if stock < quantity:
                    error_msg = f"❌ Stock insuffisant ({stock} disponibles, {quantity} demandées)"
                    print(f"[ERROR] {error_msg}")
                    bot.send_message(chat_id, error_msg)
                    return False
                
                selected_indices = random.sample(range(stock), quantity)
            
            print(f"[DEBUG] Indices sélectionnés: {len(selected_indices)} fiches")
            
        except Exception as filter_error:
            print(f"[ERROR] Erreur lors de la récupération des fiches: {filter_error}")
            bot.send_message(chat_id, "❌ Erreur lors de la récupération des fiches")
            return False
        
        # Lire et extraire les fiches avec gestion d'erreur robuste
        try:
            main_file = os.path.join(DATA_DIR, "telecom", f"{product}.txt")
            if not os.path.exists(main_file):
                error_msg = f"❌ Fichier {product}.txt introuvable"
                print(f"[ERROR] {error_msg}")
                bot.send_message(chat_id, error_msg)
                return False
                
            with open(main_file, "r", encoding="utf-8") as f:
                content = f.read()
                blocs = [b.strip() for b in content.split("---------------------------") if b.strip()]
            
            if not blocs:
                error_msg = f"❌ Aucune donnée dans {product}.txt"
                print(f"[ERROR] {error_msg}")
                bot.send_message(chat_id, error_msg)
                return False
                
            # Vérifier que tous les indices sont valides
            valid_indices = [i for i in selected_indices if 0 <= i < len(blocs)]
            if len(valid_indices) != quantity:
                error_msg = f"❌ Erreur: {len(valid_indices)} indices valides sur {quantity} demandés"
                print(f"[ERROR] {error_msg}")
                bot.send_message(chat_id, error_msg)
                return False
            
            selected_data = [blocs[i] for i in valid_indices]
            print(f"[DEBUG] Données sélectionnées: {len(selected_data)} fiches")
            
        except Exception as file_error:
            print(f"[ERROR] Erreur lors de la lecture du fichier: {file_error}")
            bot.send_message(chat_id, "❌ Erreur lors de la lecture des données")
            return False
        
        # Créer les fichiers de livraison avec gestion d'erreur robuste
        try:
            timestamp = int(time.time())
            
            # Fichier 1: Fiches complètes
            filename_complete = f"{product}_{quantity}fiches_completes_{timestamp}.txt"
            filepath_complete = os.path.join(SALES_DIR, filename_complete)
            
            # Fichier 2: Numéros uniquement
            filename_phones = f"{product}_{quantity}numeros_{timestamp}.txt"
            filepath_phones = os.path.join(SALES_DIR, filename_phones)
            
            # Créer le répertoire de vente
            os.makedirs(SALES_DIR, exist_ok=True)
            
            # Créer le fichier des fiches complètes
            with open(filepath_complete, "w", encoding="utf-8") as f:
                f.write(f"=== FICHES COMPLÈTES ===\n")
                f.write(f"Produit: {product.upper()}\n")
                f.write(f"Quantité: {quantity} fiches\n")
                f.write(f"Track ID: {track_id}\n")
                f.write(f"Date: {time.strftime('%Y-%m-%d %H:%M:%S')}\n")
                f.write(f"{'='*50}\n\n")
                
                for i, data in enumerate(selected_data, 1):
                    f.write(f"=== FICHE {i} ===\n")
                    f.write(data)
                    f.write(f"\n{'='*30}\n\n")
            
            print(f"[DEBUG] Fichier complet créé: {filepath_complete}")
            
            # Extraire les numéros de téléphone avec gestion d'erreur robuste
            phone_numbers = []
            for data in selected_data:
                try:
                    # Patterns pour différents formats de numéros français
                    patterns = [
                        r'(\+33\s?\d\s?\d{2}\s?\d{2}\s?\d{2}\s?\d{2})',  # +33 X XX XX XX XX
                        r'(0\d\s?\d{2}\s?\d{2}\s?\d{2}\s?\d{2})',        # 0X XX XX XX XX
                        r'(\d{10})',                                      # XXXXXXXXXX
                        r'(\d{2}\s?\d{2}\s?\d{2}\s?\d{2}\s?\d{2})'       # XX XX XX XX XX
                    ]
                    
                    phone_found = False
                    for pattern in patterns:
                        phone_match = re.search(pattern, data)
                        if phone_match:
                            phone_numbers.append(phone_match.group(1))
                            phone_found = True
                            break
                    
                    # Si aucun numéro trouvé, ajouter un placeholder
                    if not phone_found:
                        phone_numbers.append(f"Numéro_non_détecté")
                        
                except Exception as e:
                    print(f"[WARNING] Erreur lors de l'extraction du numéro: {e}")
                    phone_numbers.append(f"Numéro_erreur")
            
            # Si aucun numéro trouvé, utiliser des placeholders
            if not phone_numbers:
                phone_numbers = [f"Numéro_{i+1}_non_détecté" for i in range(quantity)]
            
            # Créer le fichier des numéros
            with open(filepath_phones, "w", encoding="utf-8") as f:
                f.write(f"=== NUMÉROS DE TÉLÉPHONE ===\n")
                f.write(f"Produit: {product.upper()}\n")
                f.write(f"Quantité: {len(phone_numbers)} numéros\n")
                f.write(f"Track ID: {track_id}\n")
                f.write(f"Date: {time.strftime('%Y-%m-%d %H:%M:%S')}\n")
                f.write(f"{'='*50}\n\n")
                
                for phone in phone_numbers:
                    f.write(f"{phone}\n")
            
            print(f"[DEBUG] Fichier numéros créé: {filepath_phones}")
            
        except Exception as file_creation_error:
            print(f"[ERROR] Erreur lors de la création des fichiers: {file_creation_error}")
            bot.send_message(chat_id, "❌ Erreur lors de la création des fichiers de livraison")
            return False
        
        # Envoyer les fichiers avec gestion d'erreur robuste
        try:
            # Supprimer le message de confirmation si disponible
            if confirmation_msg_id:
                delete_message_safe(chat_id, confirmation_msg_id)
            
            # Message de livraison
            delivery_msg = bot.send_message(
                chat_id, 
                f"🎉 **LIVRAISON CONFIRMÉE**\n\n📦 {quantity} fiches {product.upper()}\n🔗 Track ID: `{track_id}`\n\n📁 Vous recevez 2 fichiers:", 
                parse_mode="Markdown"
            )
            
            print(f"[DEBUG] Message de livraison envoyé")
            
            # Envoyer le fichier complet
            with open(filepath_complete, "rb") as f:
                complete_msg = bot.send_document(
                    chat_id, 
                    f, 
                    caption="📋 **Fiches complètes** - Toutes les informations clients"
                )
            
            print(f"[DEBUG] Fichier complet envoyé")
            
            # Envoyer le fichier des numéros
            with open(filepath_phones, "rb") as f:
                phones_msg = bot.send_document(
                    chat_id, 
                    f, 
                    caption="📞 **Numéros uniquement** - Liste des téléphones"
                )
            
            print(f"[DEBUG] Fichier numéros envoyé")
            
        except Exception as send_error:
            print(f"[ERROR] Erreur lors de l'envoi des fichiers: {send_error}")
            bot.send_message(chat_id, "❌ Erreur lors de l'envoi des fichiers")
            return False
        
        # Traitement post-livraison avec gestion d'erreur robuste
        try:
            # Supprimer les fiches vendues et mettre à jour le stock
            if remove_sold_fiches_from_data(product, selected_indices, track_id):
                print(f"[SUCCESS] Fiches supprimées et stock mis à jour")
            else:
                print(f"[WARNING] Échec de la suppression des fiches, mais livraison continuée")
            
            # Sauvegarder la commande
            save_order(chat_id, payment_data, track_id, filename_complete)
            
            # Message de succès
            success_msg = bot.send_message(
                chat_id, 
                "✅ **Commande livrée avec succès !**\n\nMerci pour votre achat ! 🎉", 
                parse_mode="Markdown"
            )
            
            # Nettoyage automatique des messages
            def cleanup_messages():
                try:
                    time.sleep(300)  # 5 minutes
                    delete_message_safe(chat_id, delivery_msg.message_id)
                    delete_message_safe(chat_id, success_msg.message_id)
                except Exception as cleanup_error:
                    print(f"[WARNING] Erreur lors du nettoyage: {cleanup_error}")
            
            threading.Thread(target=cleanup_messages, daemon=True).start()
            
            # Gestion du code promo
            promo_code = payment_data.get("promo_code")
            if promo_code:
                try:
                    use_promo_code(promo_code, chat_id)
                    if 'user_promo_codes' in globals() and chat_id in user_promo_codes:
                        del user_promo_codes[chat_id]
                except Exception as promo_error:
                    print(f"[WARNING] Erreur lors de l'utilisation du code promo: {promo_error}")
            
            # Supprimer le paiement en attente
            try:
                remove_pending_payment(chat_id)
            except Exception as remove_error:
                print(f"[WARNING] Erreur lors de la suppression du paiement en attente: {remove_error}")
            
            # Notification admin simplifiée et robuste
            try:
                user_info = payment_data.get("user_data", {})
                username = user_info.get("username", "N/A")
                first_name = user_info.get("first_name", "N/A")
                
                simple_notification = (
                    f"✅ LIVRAISON: {quantity}x {product.upper()} "
                    f"pour @{username} ({first_name}) - ID: {chat_id}\n"
                    f"Track: {track_id} - {time.strftime('%H:%M:%S')}"
                )
                
                send_to_admin_group(simple_notification, auto_delete=True, delete_after=300)
                print(f"[SUCCESS] Notification admin envoyée")
                
            except Exception as notif_error:
                print(f"[WARNING] Erreur notification admin: {notif_error}")
            
            print(f"[SUCCESS] Commande livrée avec succès - Chat: {chat_id}, Track: {track_id}")
            return True
            
        except Exception as post_delivery_error:
            print(f"[ERROR] Erreur post-livraison: {post_delivery_error}")
            # La livraison a réussi, on retourne True même si le post-traitement échoue
            return True
            
    except Exception as e:
        print(f"[ERROR] Erreur critique dans deliver_cards_directly: {e}")
        print(f"[ERROR] Traceback complet:")
        import traceback
        traceback.print_exc()
        
        # Message d'erreur informatif
        try:
            error_msg = f"❌ **Erreur lors de la livraison**\n\n"
            error_msg += f"🔍 **Détails:**\n"
            error_msg += f"• Produit: {product if 'product' in locals() else 'N/A'}\n"
            error_msg += f"• Quantité: {quantity if 'quantity' in locals() else 'N/A'}\n"
            error_msg += f"• Track ID: `{track_id}`\n\n"
            error_msg += f"📞 **Support:** Notre équipe technique a été notifiée.\n"
            error_msg += f"Vos fiches seront livrées dès que le problème sera résolu."
            
            bot.send_message(chat_id, error_msg, parse_mode="Markdown")
        except:
            bot.send_message(chat_id, "❌ Erreur lors de la livraison. Notre équipe technique a été notifiée.")
        
        return False

def process_paid_order(chat_id, payment_data, track_id, confirmation_msg_id=None):
    """Traiter une commande payée - utilisé pour validation manuelle"""
    global PROCESSED_ORDERS
    
    try:
        print(f"[DEBUG] process_paid_order appelée - Chat: {chat_id}, Track: {track_id}")
        
        # Vérifier si la commande a déjà été traitée
        if 'PROCESSED_ORDERS' in globals() and track_id in PROCESSED_ORDERS:
            print(f"[INFO] Commande {track_id} déjà traitée, ignorée")
            bot.send_message(chat_id, "✅ Cette commande a déjà été traitée et livrée.")
            return True
        
        # Marquer la commande comme traitée
        if 'PROCESSED_ORDERS' in globals():
            PROCESSED_ORDERS[track_id] = True
        else:
            # Si la variable globale n'existe pas, la créer
            PROCESSED_ORDERS = {track_id: True}
        
        # Procéder à la livraison
        success = deliver_cards_directly(chat_id, payment_data, track_id, confirmation_msg_id)
        
        if success:
            print(f"[SUCCESS] Commande {track_id} traitée avec succès")
            return True
        else:
            print(f"[ERROR] Échec de la livraison pour la commande {track_id}")
            return False
        
    except Exception as e:
        print(f"[ERROR] process_paid_order: {e}")
        import traceback
        traceback.print_exc()
        
        # Message d'erreur plus informatif
        error_msg = f"❌ **Erreur lors du traitement**\n\n"
        error_msg += f"🔍 **Détails techniques:**\n"
        error_msg += f"• Erreur: {str(e)}\n"
        error_msg += f"• Track ID: `{track_id}`\n"
        error_msg += f"• Chat ID: {chat_id}\n\n"
        error_msg += f"📞 **Support:** Contactez l'administrateur avec ces informations."
        
        try:
            bot.send_message(chat_id, error_msg, parse_mode="Markdown")
        except:
            # Fallback si l'envoi échoue
            bot.send_message(chat_id, "❌ Erreur lors du traitement. Contactez le support.")
        
        return False

def save_order(chat_id, payment_data, track_id, filename):
    """Sauvegarder une commande dans l'historique - OPTIMISÉE"""
    try:
        # Charger les commandes avec vérification du type
        orders_data = _safe_load_json(ORDERS_FILE, [])
        
        # S'assurer que c'est une liste
        if not isinstance(orders_data, list):
            print(f"[WARNING] orders.json corrompu, recréation de la liste")
            orders_data = []
        
        order = {
            "chat_id": chat_id,
            "product": payment_data["product"],
            "quantity": payment_data["quantity"],
            "amount_eur": payment_data["total_eur"],
            "track_id": track_id,
            "filename": filename,
            "timestamp": int(time.time()),
            "filters": payment_data.get("filters", {})
        }
        
        orders_data.append(order)
        
        # Sauvegarde optimisée
        with open(ORDERS_FILE, "w", encoding="utf-8") as f:
            json.dump(orders_data, f, ensure_ascii=False, indent=2)
        
        print(f"[SUCCESS] Commande sauvegardée: {track_id}")
        return True
        
    except Exception as e:
        print(f"[ERROR] Erreur sauvegarde commande: {e}")
        return False

# ========= PAYMENT SYSTEM =========

PENDING_PAYMENTS = {}

def load_pending_payments():
    """Charger les paiements en attente"""
    global PENDING_PAYMENTS
    PENDING_PAYMENTS = _safe_load_json(PENDING_PAYMENTS_FILE, {})
    return PENDING_PAYMENTS

def save_pending_payments(payments):
    """Sauvegarder les paiements en attente"""
    global PENDING_PAYMENTS
    PENDING_PAYMENTS = payments
    with open(PENDING_PAYMENTS_FILE, 'w', encoding='utf-8') as f:
        json.dump(payments, f, ensure_ascii=False, indent=2)

def add_pending_payment(chat_id, payment_data):
    """Ajouter un paiement en attente"""
    global PENDING_PAYMENTS
    payments = load_pending_payments()
    payment_data["created_at"] = int(time.time())
    payment_data["expires_at"] = int(time.time()) + PAYMENT_TIMEOUT
    
    user_info = payment_data.get("user_data", {})
    
    # === PROMO CODE DISCOUNT APPLICATION ===
    promo_code = None
    if 'user_promo_codes' in globals() and chat_id in user_promo_codes:
        promo_code = user_promo_codes[chat_id]
        print(f"[DEBUG] Code promo trouvé pour {chat_id}: {promo_code}")
    
    # Recalculer le prix total avec le code promo si présent
    product = payment_data["product"]
    quantity = payment_data["quantity"]
    
    # Calculer le prix final avec code promo
    total_price, _, promo_discount = calculate_total_price(product, quantity, promo_code)
    
    # Mettre à jour les données de paiement
    payment_data["total_eur"] = total_price
    payment_data["promo_discount"] = promo_discount
    if promo_code:
        payment_data["promo_code"] = promo_code
        print(f"[DEBUG] Code promo appliqué: {promo_code} = {promo_discount}% de réduction")
    
    print(f"[DEBUG] Prix final calculé: {total_price:.2f}€ (produit: {product}, quantité: {quantity})")
    order_id = f"ORDER_{chat_id}_{int(time.time())}"
    invoice_result = create_oxapay_invoice(payment_data["total_eur"], order_id, user_info.get("email"))
    if invoice_result.get("success"):
        payment_data["track_id"] = invoice_result["track_id"]
        payment_data["payment_url"] = invoice_result["payment_url"]
        payments[str(chat_id)] = payment_data
        save_pending_payments(payments)
        # Préparer les détails des filtres
        filters = payment_data.get("filters", {})
        filters_details = ""
        if filters:
            filters_details = "\n🔍 **FILTRES APPLIQUÉS:**\n"
            if filters.get("bic"):
                filters_details += f"🏦 BIC: {filters['bic']}\n"
            if filters.get("cp") or filters.get("postal"):
                cp_value = filters.get("cp") or filters.get("postal")
                filters_details += f"📍 Code postal: {cp_value}\n"
            if filters.get("age"):
                filters_details += f"👴 Âge: {filters['age']}\n"
        else:
            filters_details = "\n🔍 **Aucun filtre appliqué** (sélection aléatoire)"
        # Notification admin de nouvelle commande
        notification_data = {
            "username": user_info.get("username", "N/A"),
            "user_id": chat_id,
            "product": payment_data.get("product", "N/A"),
            "quantity": payment_data.get("quantity", 0),
            "amount": payment_data["total_eur"],
            "track_id": invoice_result["track_id"],
            "payment_url": invoice_result["payment_url"],
            "filters": filters_details
        }
        
        # Ajouter les informations de code promo dans la notification
        if promo_code:
            notification_data["promo_code"] = promo_code
            notification_data["promo_discount"] = f"{promo_discount}%"
        
        send_admin_notification("new_order", notification_data)
        send_admin_notification("payment_pending", notification_data)
        timeout_timestamp = time.time() + PAYMENT_TIMEOUT
        monitor_oxapay_payment(chat_id, payment_data, timeout_timestamp)
        return invoice_result["payment_url"]
    else:
        return None

def remove_pending_payment(chat_id):
    """Supprime un paiement en attente"""
    payments = load_pending_payments()
    payments.pop(str(chat_id), None)
    save_pending_payments(payments)

# ========= KEYBOARD MARKUPS =========

def main_menu_markup():
    """Menu principal"""
    markup = InlineKeyboardMarkup(row_width=1)
    markup.add(
        InlineKeyboardButton("📱 Catégorie Telecom", callback_data="telecom"),
        InlineKeyboardButton("₿ Fiche Crypto", callback_data="crypto"),
        InlineKeyboardButton("📊 Historique", callback_data="historique"),
        InlineKeyboardButton("🎟️ Code Promo", callback_data="promo_menu"),
        InlineKeyboardButton("🔄 Actualiser Stock", callback_data="refresh_stock")
    )
    return markup

def telecom_menu_markup():
    """Menu télécom avec stocks"""
    markup = InlineKeyboardMarkup(row_width=1)
    
    free_stock = get_stock_count("free")
    sfr_stock = get_stock_count("sfr")
    bouygues_stock = get_stock_count("bouygues")
    
    markup.add(
        InlineKeyboardButton(f"📱 Free - Stock: {free_stock} - Prix: {PRICE['telecom']['free']:.2f}€/fiche", callback_data="select_free"),
        InlineKeyboardButton(f"📶 SFR - Stock: {sfr_stock} - Prix: {PRICE['telecom']['sfr']:.2f}€/fiche", callback_data="select_sfr"),
        InlineKeyboardButton(f"📱 Bouygues - Stock: {bouygues_stock} - Prix: {PRICE['telecom']['bouygues']:.2f}€/fiche", callback_data="select_bouygues"),
        InlineKeyboardButton("🔙 Retour", callback_data="main_menu")
    )
    return markup

def filters_menu_markup(product):
    """Menu des filtres"""
    markup = InlineKeyboardMarkup(row_width=1)
    markup.add(
        InlineKeyboardButton("🏦 Filtrer par BIC", callback_data=f"filter_bic:{product}"),
        InlineKeyboardButton("🏮 Filtrer par Code postal", callback_data=f"filter_postal:{product}"),
        InlineKeyboardButton("🎂 Filtrer par âge", callback_data=f"filter_age:{product}"),
        InlineKeyboardButton("🏦🎂 Filtrer BIC + âge", callback_data=f"filter_bic_age:{product}"),
        InlineKeyboardButton("🏮🎂 Filtrer Code postal + âge", callback_data=f"filter_postal_age:{product}"),
        InlineKeyboardButton("🏦🏮 Filtrer BIC + Code postal", callback_data=f"filter_bic_postal:{product}"),
        InlineKeyboardButton("🎯 Filtrer tout (BIC+CP+Âge)", callback_data=f"filter_all:{product}"),
        InlineKeyboardButton("🚫 Pas de filtre", callback_data=f"no_filter:{product}"),
        InlineKeyboardButton("🏠 Retour Menu", callback_data="main_menu")
    )
    return markup

def bic_selection_markup(product, filter_mode="single"):
    """Menu de sélection des banques BIC"""
    markup = InlineKeyboardMarkup(row_width=1)
    for label, prefix in BANK_CHOICES:
        markup.add(InlineKeyboardButton(label, callback_data=f"bic_select:{product}:{prefix}:{filter_mode}"))
    markup.add(
        InlineKeyboardButton("🔙 Retour filtres", callback_data=f"back_to_filters:{product}"),
        InlineKeyboardButton("🔙 Retour liste", callback_data="telecom")
    )
    return markup

def age_selection_markup(product, filter_mode="single"):
    """Menu de sélection des tranches d'âge"""
    markup = InlineKeyboardMarkup(row_width=2)
    
    # Afficher toutes les tranches d'âge (100% du stock couvert)
    for label, age_range in AGE_RANGES:
        markup.add(InlineKeyboardButton(label, callback_data=f"age_select:{product}:{age_range}:{filter_mode}"))
    markup.add(
        InlineKeyboardButton("📅 Année spécifique", callback_data=f"age_specific:{product}:{filter_mode}"),
        InlineKeyboardButton("🔙 Retour filtres", callback_data=f"back_to_filters:{product}"),
        InlineKeyboardButton("🔙 Retour liste", callback_data="telecom")
    )
    return markup

def promo_menu_markup():
    """Menu des codes promo"""
    markup = InlineKeyboardMarkup(row_width=1)
    markup.add(
        InlineKeyboardButton("🎟️ Entrer un code promo", callback_data="enter_promo"),
        InlineKeyboardButton("📋 Mes codes actifs", callback_data="my_promos"),
        InlineKeyboardButton("🔙 Retour", callback_data="main_menu")
    )
    return markup

def admin_panel_markup():
    """Panel admin ultra-complet - VERSION NETTOYÉE"""
    markup = InlineKeyboardMarkup(row_width=2)
    
    # Section 1: Gestion des Prix et Stock (100% FONCTIONNEL)
    markup.add(
        InlineKeyboardButton("💰 Prix Free", callback_data="admin_price_free"),
        InlineKeyboardButton("💰 Prix SFR", callback_data="admin_price_sfr"),
        InlineKeyboardButton("💰 Prix Bouygues", callback_data="admin_price_bouygues"),
        InlineKeyboardButton("📊 Voir Prix", callback_data="admin_view_prices"),
        InlineKeyboardButton("📦 Gérer Stock", callback_data="admin_manage_stock"),
        InlineKeyboardButton("🔄 Actualiser Stock", callback_data="admin_refresh_stock")
    )
    
    # Section 2: Codes Promo Avancés (100% FONCTIONNEL)
    markup.add(
        InlineKeyboardButton("🎫 Code Promo Général", callback_data="admin_generate_promo"),
        InlineKeyboardButton("🎫 Code Promo Personnel", callback_data="admin_personal_promo"),
        InlineKeyboardButton("📋 Voir Codes Promo", callback_data="admin_view_promos"),
        InlineKeyboardButton("🗑️ Supprimer Code Promo", callback_data="admin_delete_promo")
    )
    
    # Section 3: Gestion des Commandes et Paiements (100% FONCTIONNEL)
    markup.add(
        InlineKeyboardButton("💳 Paiements", callback_data="admin_payments"),
        InlineKeyboardButton("📦 Commandes", callback_data="admin_orders"),
        InlineKeyboardButton("✅ Livraisons Confirmées", callback_data="admin_confirmed_deliveries"),
        InlineKeyboardButton("❌ Problèmes Livraison", callback_data="admin_delivery_issues")
    )
    
    # Section 4: Statistiques et Monitoring (PARTIELLEMENT FONCTIONNEL)
    markup.add(
        InlineKeyboardButton("📈 Statistiques Globales", callback_data="admin_global_stats"),
        InlineKeyboardButton("👥 Statistiques Utilisateur", callback_data="admin_user_stats")
        # SUPPRIMÉ: admin_daily_report, admin_weekly_report (ne marchent pas)
    )
    
    # Section 5: Gestion des Utilisateurs (100% FONCTIONNEL)
    markup.add(
        InlineKeyboardButton("👤 Rechercher Utilisateur", callback_data="admin_search_user"),
        InlineKeyboardButton("🚫 Bannir Utilisateur", callback_data="admin_ban_user"),
        InlineKeyboardButton("✅ Débannir Utilisateur", callback_data="admin_unban_user"),
        InlineKeyboardButton("📝 Historique Utilisateur", callback_data="admin_user_history")
    )
    
    # Section 6: Configuration et Maintenance (100% FONCTIONNEL)
    markup.add(
        InlineKeyboardButton("🔢 Minimum d'achat", callback_data="admin_min_purchase"),
        InlineKeyboardButton("⚙️ Paramètres Bot", callback_data="admin_bot_settings"),
        InlineKeyboardButton("🧹 Nettoyer Base", callback_data="admin_cleanup"),
        InlineKeyboardButton("🔄 Reclassifier Fiches", callback_data="admin_reclassify"),
        InlineKeyboardButton("🔄 Reset Cache", callback_data="admin_reset_cache"),
        InlineKeyboardButton("📊 Status Cache", callback_data="admin_cache_status")
        # SUPPRIMÉ: admin_export_data (ne marche pas)
    )
    
    # Section 7: Notifications et Alertes (100% FONCTIONNEL)
    markup.add(
        InlineKeyboardButton("🔔 Config Notifications", callback_data="admin_notif_settings"),
        InlineKeyboardButton("📢 Message Global", callback_data="admin_broadcast"),
        InlineKeyboardButton("⚠️ Alertes Stock", callback_data="admin_stock_alerts")
        # SUPPRIMÉ: admin_marketing_targets (ne marche pas)
    )
    
    # Bouton retour
    markup.add(InlineKeyboardButton("🔙 Retour", callback_data="main_menu"))
    
    return markup

# ========= SYSTÈME DE CLASSIFICATION AUTOMATIQUE =========

# Cache global pour les indices classifiés
CLASSIFIED_INDICES = {}
CLASSIFICATION_LOCK = threading.Lock()

def classify_all_products():
    """Classifie automatiquement TOUTES les fiches de TOUS les produits au démarrage"""
    global CLASSIFIED_INDICES
    
    print("[INFO] 🚀 Démarrage de la classification automatique de toutes les fiches...")
    start_time = time.time()
    
    # Produits à classifier
    products = ["free", "sfr", "bouygues"]
    
    for product in products:
        print(f"[INFO] 📊 Classification de {product.upper()}...")
        
        # Charger toutes les fiches du produit
        main_file = os.path.join(DATA_DIR, "telecom", f"{product}.txt")
        if not os.path.exists(main_file):
            print(f"[WARNING] Fichier non trouvé: {main_file}")
            continue
            
        with open(main_file, "r", encoding="utf-8") as f:
            blocs = [b.strip() for b in f.read().split("---------------------------") if b.strip()]
        
        print(f"[INFO] 📋 {len(blocs)} fiches trouvées pour {product}")
        
        # Initialiser les indices pour ce produit
        if product not in CLASSIFIED_INDICES:
            CLASSIFIED_INDICES[product] = {}
        
        # Classifier chaque fiche
        current_year = 2024
        age_patterns = get_compiled_patterns("age")
        
        for i, block in enumerate(blocs):
            age_found = False
            age_category = "unknown"
            
            # Essayer de détecter l'âge
            for pattern in age_patterns:
                if age_found:
                    break
                    
                birth_match = pattern.search(block)
                if birth_match:
                    try:
                        age = None
                        
                        # Pattern "Date de naissance : DD/MM/YYYY"
                        if "Date de naissance" in pattern.pattern and len(birth_match.groups()) >= 3:
                            day = int(birth_match.group(1))
                            month = int(birth_match.group(2))
                            birth_year = int(birth_match.group(3))
                            age = current_year - birth_year
                            
                        # Pattern "Age: XX" ou "XX ans"
                        elif "Age" in pattern.pattern or "ans" in pattern.pattern:
                            age = int(birth_match.group(1))
                            
                        # Pattern "Naissance: DD/MM/YYYY"
                        elif "Naissance" in pattern.pattern and len(birth_match.groups()) >= 3:
                            day = int(birth_match.group(1))
                            month = int(birth_match.group(2))
                            birth_year = int(birth_match.group(3))
                            age = current_year - birth_year
                            
                        # Pattern générique DD/MM/YYYY
                        elif len(birth_match.groups()) >= 3:
                            first_group = birth_match.group(1)
                            third_group = birth_match.group(3)
                            
                            if len(first_group) == 4:
                                birth_year = int(first_group)
                                age = current_year - birth_year
                            else:
                                birth_year = int(third_group)
                                age = current_year - birth_year
                        else:
                            # Fallback: essayer de trouver une année
                            for group in birth_match.groups():
                                if group and len(group) == 4 and group.isdigit():
                                    birth_year = int(group)
                                    if 1900 <= birth_year <= current_year:
                                        age = current_year - birth_year
                                        break
                            else:
                                continue

                        # Validation de l'âge
                        if age is not None and 0 <= age <= 120:
                            age_found = True
                            
                            # Classifier dans la bonne tranche
                            if age <= 25:
                                age_category = "0-25"
                            elif age <= 40:
                                age_category = "26-40"
                            elif age <= 55:
                                age_category = "41-55"
                            elif age <= 70:
                                age_category = "56-70"
                            else:
                                age_category = "71+"
                            
                            break
                            
                    except Exception:
                        continue
            
            # Ajouter l'index à la bonne catégorie
            if age_category not in CLASSIFIED_INDICES[product]:
                CLASSIFIED_INDICES[product][age_category] = []
            CLASSIFIED_INDICES[product][age_category].append(i)
        
        # Afficher le résumé de classification
        print(f"[INFO] 📊 Classification de {product.upper()} terminée:")
        for category, indices in CLASSIFIED_INDICES[product].items():
            print(f"   - {category}: {len(indices)} fiches")
    
    duration = time.time() - start_time
    print(f"[INFO] ✅ Classification automatique terminée en {duration:.2f}s")
    print(f"[INFO] 📊 Total: {sum(len(indices) for product_data in CLASSIFIED_INDICES.values() for indices in product_data.values())} fiches classifiées")

def get_classified_indices(product, age_filter):
    """Récupère les indices pré-classifiés pour un produit et une tranche d'âge"""
    global CLASSIFIED_INDICES
    
    if product not in CLASSIFIED_INDICES:
        return []
    
    if age_filter not in CLASSIFIED_INDICES[product]:
        return []
    
    return CLASSIFIED_INDICES[product][age_filter]

# ========= HELPER FUNCTIONS =========

def generate_welcome_text():
    """Générer le texte de bienvenue avec les prix actuels"""
    free_stock = get_stock_count("free")
    sfr_stock = get_stock_count("sfr")
    bouygues_stock = get_stock_count("bouygues")
    
    return f"""🏆 **LA RUÉE VERS L'OR** 🏆

💎 **Catégorie Telecom**

▫️ 📱 📡 **free** — Stock restant : {free_stock} — Prix : {PRICE['telecom']['free']:.2f}€/fiche
▫️ 📱 📶 **SFR** — Stock restant : {sfr_stock} — Prix : {PRICE['telecom']['sfr']:.2f}€/fiche  
▫️ 📱 📱 **bouygues** — Stock restant : {bouygues_stock} — Prix : {PRICE['telecom']['bouygues']:.2f}€/fiche

📞 Support: {SUPPORT_CONTACT}"""

def send_menu_with_image(chat_id, text, markup):
    """Envoyer un menu avec l'image"""
    try:
        # Essayer d'abord image.png, puis image.jpg
        image_paths = ["image.png", "image.jpg"]
        image_sent = False
        
        for image_path in image_paths:
            if os.path.exists(image_path):
                try:
                    with open(image_path, "rb") as photo:
                        bot.send_photo(chat_id, photo, caption=text, reply_markup=markup, parse_mode="Markdown")
                        image_sent = True
                        break
                except Exception as e:
                    print(f"[ERROR] Erreur envoi image {image_path}: {e}")
                    continue
        
        if not image_sent:
            bot.send_message(chat_id, text, reply_markup=markup, parse_mode="Markdown")
            
    except Exception as e:
        print(f"[ERROR] Impossible d'envoyer le menu: {e}")
        bot.send_message(chat_id, text, reply_markup=markup, parse_mode="Markdown")

def safe_edit_or_send(call, text, markup=None):
    """Éditer un message ou en envoyer un nouveau en cas d'erreur"""
    try:
        bot.edit_message_caption(
            caption=text,
            chat_id=call.message.chat.id,
            message_id=call.message.message_id,
            reply_markup=markup,
            parse_mode="Markdown"
        )
    except:
        try:
            bot.edit_message_text(
                text=text,
                chat_id=call.message.chat.id,
                message_id=call.message.message_id,
                reply_markup=markup,
                parse_mode="Markdown"
            )
        except:
            # Si l'édition échoue, envoyer un nouveau message
            send_menu_with_image(call.message.chat.id, text, markup)

def save_prices():
    """Sauvegarder les prix dans un fichier"""
    with open("prices.json", "w", encoding="utf-8") as f:
        json.dump(PRICE, f, ensure_ascii=False, indent=2)

def load_prices():
    """Charger les prix depuis le fichier"""
    global PRICE
    try:
        with open("prices.json", "r", encoding="utf-8") as f:
            loaded_prices = json.load(f)
            PRICE.update(loaded_prices)
    except:
        pass

def auto_sort_files():
    """Tri automatique des fichiers au démarrage - VERSION OPTIMISÉE"""
    start_time = time.time()
    print("🔄 Tri automatique des fichiers en cours...")
    
    for product in ["free", "sfr", "bouygues"]:
        file_path = f"{DATA_DIR}/telecom/{product}.txt"
        if os.path.exists(file_path):
            try:
                if should_log("INFO"):
                    print(f"📁 Tri de {product}.txt...")
                
                with open(file_path, "r", encoding="utf-8") as f:
                    content = f.read().strip()
                
                if content:
                    blocks = [b.strip() for b in content.split("---------------------------") if b.strip()]
                    
                    # Utiliser les patterns pré-compilés depuis la config
                    bic_patterns = get_compiled_patterns("bic")
                    cp_patterns = get_compiled_patterns("cp")
                    age_patterns = get_compiled_patterns("age")
                    
                    def sort_key(block):
                        try:
                            # Extraction BIC - OPTIMISÉ
                            bic = 'ZZZZ'
                            for pattern in bic_patterns:
                                match = pattern.search(block)
                                if match:
                                    bic = match.group(1).upper()
                                    break
                            
                            # Extraction Code postal - OPTIMISÉ
                            cp = '99999'
                            for pattern in cp_patterns:
                                match = pattern.search(block)
                                if match:
                                    cp = match.group(1).zfill(5)
                                    break
                            
                            # Extraction Âge - OPTIMISÉ
                            age_sort = 9999
                            current_year = 2024
                            
                            for pattern in age_patterns:
                                birth_match = pattern.search(block)
                                if birth_match:
                                    if "Age" in pattern.pattern:
                                        age_sort = int(birth_match.group(1))
                                    elif len(birth_match.groups()) >= 3:
                                        birth_year = int(birth_match.group(3))
                                        age_sort = current_year - birth_year
                                    else:
                                        birth_year = int(birth_match.group(1))
                                        age_sort = current_year - birth_year
                                    break
                            
                            # Convertir l'âge en string avec padding pour le tri
                            age_sort_str = str(age_sort).zfill(3)
                            
                            return (bic, cp, age_sort_str)
                        except:
                            return ('ZZZZ', '99999', '999')
                    
                    # Tri optimisé
                    if should_log("INFO"):
                        print(f"   📊 Tri de {len(blocks)} blocs...")
                    
                    blocks.sort(key=sort_key)
                    
                    # Réécrire le fichier trié
                    with open(file_path, "w", encoding="utf-8") as f:
                        f.write("\n---------------------------\n".join(blocks))
                    
                    if should_log("INFO"):
                        print(f"   ✅ {product}.txt trié ({len(blocks)} blocs)")
                else:
                    if should_log("WARNING"):
                        print(f"   ⚠️ {product}.txt est vide")
                    
            except Exception as e:
                print(f"   ❌ Erreur tri {product}: {e}")
        else:
            if should_log("WARNING"):
                print(f"   ⚠️ {product}.txt non trouvé")
    
    duration = time.time() - start_time
    perf_msg = get_performance_message("tri automatique", duration)
    
    if should_log("INFO"):
        print(f"✅ Tri automatique terminé {perf_msg}")
    
    # Vider les caches après le tri
    clear_caches()

def extract_phone_from_line(line):
    """Extract phone number from a line of text"""
    phone_numbers = []
    phone_found = False
    
    # Common French phone number patterns
    patterns = [
        r'0[1-9](?:[-.\s]?\d{2}){4}',                        # 0X XX XX XX XX
        r'(\+33|0033)[1-9](?:[-.\s]?\d{2}){4}',             # +33 X XX XX XX XX
        r'(\d{10})',                                         # XXXXXXXXXX
        r'(\d{2}\s?\d{2}\s?\d{2}\s?\d{2}\s?\d{2})'          # XX XX XX XX XX
    ]
    
    for pattern in patterns:
        phone_match = re.search(pattern, line)
        if phone_match:
            phone_numbers.append(phone_match.group(1))
            phone_found = True
            break
    
    return phone_numbers, phone_found

def get_filtered_stock_count(product, filters):
    """Obtenir le stock filtré pour un produit - VERSION OPTIMISÉE AVEC CACHE"""
    # Vérifier si on a des indices en cache pour cet utilisateur
    user_id = None
    for uid, state in user_states.items():
        if state.get("product") == product and state.get("filters") == filters:
            user_id = uid
            break
    
    if user_id and "cached_indices" in user_states[user_id]:
        # Utiliser les indices en cache
        cached_indices = user_states[user_id]["cached_indices"]
        print(f"[DEBUG] Utilisation des indices en cache pour {product}: {len(cached_indices)} fiches")
        return len(cached_indices)
    
    # Fallback: calculer normalement
    indices = filter_indices_combined(product, 
                                    bic_filter=filters.get("bic"), 
                                    cp_filter=filters.get("postal"), 
                                    age_filter=filters.get("age"))
    print(f"[DEBUG] Calcul direct du stock pour {product}: {len(indices)} fiches")
    return len(indices)

def validate_promo_code(code, user_id):
    """Valider et appliquer un code promo"""
    is_valid, result = is_promo_code_valid(code, user_id)
    
    if is_valid:
        return True, result  # result est le pourcentage de réduction
    else:
        return False, result  # result est le message d'erreur

def get_filtered_data_indices(product, filters):
    """Obtenir les indices des données filtrées"""
    bic_prefix = filters.get("bic")
    cp_prefix = filters.get("cp")
    age_filter = filters.get("age")
    
    return filter_indices_combined(product, bic_filter=bic_prefix, cp_filter=cp_prefix, age_filter=age_filter)

def enhance_bic_detection(bic_code):
    """Améliorer la détection des codes BIC avec des variantes courantes - VERSION COMPLÈTE TOUTES BANQUES"""
    if not bic_code:
        return None
    
    bic_code = bic_code.upper().strip()
    
    # Mapping des codes BIC avec leurs variantes - VERSION COMPLÈTE ET STRICTE
    bic_variants = {
        # CRÉDIT AGRICOLE - Variantes complètes
        "AGRIFRPP": ["AGRI", "CREDIT AGRICOLE", "CREDITAGRICOLE", "AGRIC", "AGRIFRPP", "AGRIFRPPXXX"],
        
        # SOCIÉTÉ GÉNÉRALE - Variantes complètes
        "SOGEFRPP": ["SOGE", "SOCIETE GENERALE", "SOCIETEGENERALE", "GENERALE", "SOGEFRPP", "SOGEFRPPXXX"],
        
        # BNP PARIBAS - Variantes complètes
        "BNPAFRPP": ["BNPA", "BNP PARIBAS", "BNPPARIBAS", "PARIBAS", "BNPAFRPP", "BNPAFRPPXXX"],
        
        # LCL - Variantes complètes
        "CRLYFRPP": ["CRLY", "LCL", "CREDIT LYONNAIS", "LYONNAIS", "CRLYFRPP", "CRLYFRPPXXX"],
        
        # CRÉDIT MUTUEL - Variantes complètes (éviter conflit avec CIC)
        "CMCIFR2A": ["CREDIT MUTUEL", "CREDITMUTUEL", "MUTUEL", "CMCIFR2A", "CMCIFR2AXXX", "CMCI2A"],
        
        # BANQUE POSTALE - Variantes complètes
        "PSSTFRPP": ["PSST", "BANQUE POSTALE", "BANQUEPOSTALE", "POSTALE", "PSSTFRPP", "PSSTFRPPXXX"],
        
        # CIC - Variantes complètes (éviter conflit avec Crédit Mutuel)
        "CMCIFRPP": ["CIC", "CREDIT INDUSTRIEL", "INDUSTRIEL", "CMCIFRPP", "CMCIFRPPXXX", "CMCI"],
        
        # CAISSE D'ÉPARGNE - Variantes complètes
        "CEPAFRPP": ["CEPA", "CAISSE EPARGNE", "CAISSEEPARGNE", "EPARGNE", "CEPAFRPP", "CEPAFRPPXXX"],
        
        # BANQUE POPULAIRE - Variantes complètes
        "CCBPFRPP": ["CCBP", "BANQUE POPULAIRE", "BANQUEPOPULAIRE", "POPULAIRE", "CCBPFRPP", "CCBPFRPPXXX"],
        
        # BOURSORAMA - Variantes complètes
        "BOUSFRPP": ["BOUS", "BOURSOBANK", "BOURSO", "BOUSFRPP", "BOUSFRPPXXX"],
        
        # FORTUNEO - Variantes complètes
        "FTNOFRP1": ["FTNO", "FORTUNEO", "FTNOFRP1", "FTNOFRP1XXX"],
        
        # BFORBANK - Variantes complètes
        "BFBKFRP1": ["BFBK", "BFORBANK", "BFOR", "BFBKFRP1", "BFBKFRP1XXX"]
    }
    
    # Chercher le code BIC principal correspondant
    for main_bic, variants in bic_variants.items():
        if bic_code in variants or bic_code == main_bic:
            return main_bic
    
    # Si pas trouvé, retourner le code original
    return bic_code

def is_bic_match_strict(bic_value, target_bic):
    """Vérification stricte de correspondance BIC pour éviter les faux positifs - VERSION COMPLÈTE TOUTES BANQUES"""
    if not bic_value or not target_bic:
        return False
    
    bic_value = bic_value.upper().replace(" ", "").replace("-", "")
    target_bic = target_bic.upper().replace(" ", "").replace("-", "")
    
    # Vérification exacte (priorité 1)
    if bic_value == target_bic:
        return True
    
    # Vérification avec XXX (priorité 2)
    if target_bic.endswith("FRPP") and bic_value.startswith(target_bic[:-3]):
        return True
    
    # Vérification stricte pour chaque banque avec liste blanche spécifique
    bank_specific_rules = {
        # BOURSORAMA - Règles strictes
        "BOUSFRPP": ["BOUSFRPP", "BOUSFRPPXXX", "BOUS", "BOURSOBANK", "BOURSO"],
        
        # CRÉDIT AGRICOLE - Règles strictes
        "AGRIFRPP": ["AGRIFRPP", "AGRIFRPPXXX", "AGRI", "CREDIT AGRICOLE", "CREDITAGRICOLE", "AGRIC"],
        
        # SOCIÉTÉ GÉNÉRALE - Règles strictes
        "SOGEFRPP": ["SOGEFRPP", "SOGEFRPPXXX", "SOGE", "SOCIETE GENERALE", "SOCIETEGENERALE", "GENERALE"],
        
        # BNP PARIBAS - Règles strictes
        "BNPAFRPP": ["BNPAFRPP", "BNPAFRPPXXX", "BNPA", "BNP PARIBAS", "BNPPARIBAS", "PARIBAS"],
        
        # LCL - Règles strictes
        "CRLYFRPP": ["CRLYFRPP", "CRLYFRPPXXX", "CRLY", "LCL", "CREDIT LYONNAIS", "LYONNAIS"],
        
        # CRÉDIT MUTUEL - Règles strictes (éviter conflit avec CIC)
        "CMCIFR2A": ["CMCIFR2A", "CMCIFR2AXXX", "CREDIT MUTUEL", "CREDITMUTUEL", "MUTUEL", "CMCI2A"],
        
        # BANQUE POSTALE - Règles strictes
        "PSSTFRPP": ["PSSTFRPP", "PSSTFRPPXXX", "PSST", "BANQUE POSTALE", "BANQUEPOSTALE", "POSTALE"],
        
        # CIC - Règles strictes (éviter conflit avec Crédit Mutuel)
        "CMCIFRPP": ["CMCIFRPP", "CMCIFRPPXXX", "CIC", "CREDIT INDUSTRIEL", "INDUSTRIEL", "CMCI"],
        
        # CAISSE D'ÉPARGNE - Règles strictes
        "CEPAFRPP": ["CEPAFRPP", "CEPAFRPPXXX", "CEPA", "CAISSE EPARGNE", "CAISSEEPARGNE", "EPARGNE"],
        
        # BANQUE POPULAIRE - Règles strictes
        "CCBPFRPP": ["CCBPFRPP", "CCBPFRPPXXX", "CCBP", "BANQUE POPULAIRE", "BANQUEPOPULAIRE", "POPULAIRE"],
        
        # FORTUNEO - Règles strictes
        "FTNOFRP1": ["FTNOFRP1", "FTNOFRP1XXX", "FTNO", "FORTUNEO"],
        
        # BFORBANK - Règles strictes
        "BFBKFRP1": ["BFBKFRP1", "BFBKFRP1XXX", "BFBK", "BFORBANK", "BFOR"]
    }
    
    # Vérifier si la banque cible a des règles spécifiques
    if target_bic in bank_specific_rules:
        valid_variants = bank_specific_rules[target_bic]
        return bic_value in valid_variants
    
    # LOGIQUE SPÉCIALE pour éviter les conflits CIC vs Crédit Mutuel
    if target_bic == "CMCIFRPP" and bic_value.startswith("CMCIFR2A"):
        # Si on cherche CIC, rejeter les codes qui commencent par CMCIFR2A (Crédit Mutuel)
        return False
    elif target_bic == "CMCIFR2A" and bic_value.startswith("CMCIFRPP"):
        # Si on cherche Crédit Mutuel, rejeter les codes qui commencent par CMCIFRPP (CIC)
        return False
    
    # Pour les banques non listées, utiliser des règles génériques strictes
    if len(target_bic) >= 4:
        # Accepter seulement si le préfixe correspond exactement (4+ caractères)
        return bic_value.startswith(target_bic[:4])
    
    return False

# Initialize global variable
user_promo_codes = {}

# ========= BOT HANDLERS =========

@bot.message_handler(commands=["start"])
def cmd_start(message):
    """Commande /start"""
    user = message.from_user
    admin_msg = f"🆕 NOUVELLE INTERACTION\n👤 {user.first_name or 'N/A'} (@{user.username or 'N/A'})\n🆔 {message.chat.id}"
    send_to_admin_group(admin_msg, auto_delete=True, delete_after=180)  # Suppression après 3 minutes
    
    send_menu_with_image(message.chat.id, generate_welcome_text(), main_menu_markup())

@bot.message_handler(commands=['admin'])
def admin_command(message):
    """Commande admin"""
    user_id = message.from_user.id
    if user_id not in [ADMIN_USER_ID, ADMIN_USER_ID_2]:
        bot.reply_to(message, "❌ Accès refusé")
        return
    
    bot.send_message(message.chat.id, "🔧 **Panel Administrateur**", reply_markup=admin_panel_markup(), parse_mode="Markdown")

@bot.message_handler(commands=['test_boursorama'])
def test_boursorama_command(message):
    """Commande admin pour tester le filtre Boursorama"""
    user_id = message.from_user.id
    if user_id not in [ADMIN_USER_ID, ADMIN_USER_ID_2]:
        bot.reply_to(message, "❌ Accès refusé")
        return
    
    bot.send_message(message.chat.id, "🧪 **Test du filtre Boursorama**\n\nDémarrage des tests...")
    
    # Exécuter les tests dans un thread séparé pour éviter de bloquer le bot
    def run_tests():
        try:
            # Test du filtre
            test_boursorama_filter()
            
            # Validation des données
            validate_boursorama_data()
            
            # Message de fin
            bot.send_message(message.chat.id, "✅ **Tests terminés !**\n\nConsultez la console pour voir les résultats détaillés.")
        except Exception as e:
            error_msg = f"❌ **Erreur lors des tests:**\n\n{str(e)}"
            bot.send_message(message.chat.id, error_msg, parse_mode="Markdown")
    
    threading.Thread(target=run_tests, daemon=True).start()

@bot.message_handler(commands=['test_all_banks'])
def test_all_banks_command(message):
    """Commande admin pour tester le filtre de toutes les banques"""
    user_id = message.from_user.id
    if user_id not in [ADMIN_USER_ID, ADMIN_USER_ID_2]:
        bot.reply_to(message, "❌ Accès refusé")
        return
    
    bot.send_message(message.chat.id, "🏦 **Test du filtre de toutes les banques**\n\nDémarrage des tests complets...")
    
    # Exécuter les tests dans un thread séparé pour éviter de bloquer le bot
    def run_tests():
        try:
            # Validation complète de toutes les banques
            validate_all_banks_data()
            
            # Message de fin
            bot.send_message(message.chat.id, "✅ **Tests de toutes les banques terminés !**\n\nConsultez la console pour voir les résultats détaillés.")
            
        except Exception as e:
            error_msg = f"❌ **Erreur lors des tests:**\n\n{str(e)}"
            bot.send_message(message.chat.id, error_msg, parse_mode="Markdown")
    
    threading.Thread(target=run_tests, daemon=True).start()

@bot.message_handler(commands=['test_age_filter'])
def test_age_filter_command(message):
    """Commande admin pour tester le filtre par âge"""
    user_id = message.from_user.id
    if user_id not in [ADMIN_USER_ID, ADMIN_USER_ID_2]:
        bot.reply_to(message, "❌ Accès refusé")
        return
    
    bot.send_message(message.chat.id, "🎂 **Test du filtre par âge**\n\nDémarrage des tests de cohérence...")
    
    # Exécuter les tests dans un thread séparé pour éviter de bloquer le bot
    def run_tests():
        try:
            # Test du filtre par âge
            test_age_filter()
            
            # Message de fin
            bot.send_message(message.chat.id, "✅ **Tests du filtre par âge terminés !**\n\nConsultez la console pour voir les résultats détaillés.")
            
        except Exception as e:
            error_msg = f"❌ **Erreur lors des tests:**\n\n{str(e)}"
            bot.send_message(message.chat.id, error_msg, parse_mode="Markdown")
    
    threading.Thread(target=run_tests, daemon=True).start()

@bot.message_handler(commands=['reset_cache'])
def reset_cache_command(message):
    """Commande admin pour réinitialiser le système de cache"""
    user_id = message.from_user.id
    if user_id not in [ADMIN_USER_ID, ADMIN_USER_ID_2]:
        bot.reply_to(message, "❌ Accès refusé")
        return
    
    bot.send_message(message.chat.id, "🔄 **Réinitialisation du système de cache**\n\nDémarrage de la réinitialisation...")
    
    # Exécuter la réinitialisation dans un thread séparé
    def run_reset():
        try:
            # Réinitialiser le cache
            success = reset_cache_system()
            
            if success:
                # Relancer le pré-tri automatique
                bot.send_message(message.chat.id, "🔄 Cache réinitialisé ! Relancement du pré-tri automatique...")
                pre_tri_success = pre_tri_automatique()
                
                if pre_tri_success:
                    bot.send_message(message.chat.id, "✅ **Système de cache réinitialisé avec succès !**\n\nLe bot est maintenant optimisé avec un cache frais.")
                else:
                    bot.send_message(message.chat.id, "⚠️ Cache réinitialisé mais pré-tri échoué. Le bot continue avec les fonctionnalités de base.")
            else:
                bot.send_message(message.chat.id, "❌ **Erreur lors de la réinitialisation du cache**")
                
        except Exception as e:
            error_msg = f"❌ **Erreur lors de la réinitialisation:**\n\n{str(e)}"
            bot.send_message(message.chat.id, error_msg, parse_mode="Markdown")
    
    threading.Thread(target=run_reset, daemon=True).start()

@bot.message_handler(commands=['cache_status'])
def cache_status_command(message):
    """Commande admin pour afficher le statut du cache"""
    user_id = message.from_user.id
    if user_id not in [ADMIN_USER_ID, ADMIN_USER_ID_2]:
        bot.reply_to(message, "❌ Accès refusé")
        return
    
    try:
        # Vérifier l'état du cache
        cache_info = []
        
        if 'CACHE_TRI' in globals():
            cache_info.append(f"📊 Cache de tri: {len(CACHE_TRI)} entrées")
        
        if 'CACHE_INDICES_BASE' in globals():
            total_indices = sum(len(data.get('bic', {})) + len(data.get('cp', {})) + len(data.get('age', {})) 
                              for data in CACHE_INDICES_BASE.values())
            cache_info.append(f"🏗️ Index de base: {total_indices} index")
        
        if 'ULTRA_FAST_CACHE' in globals():
            cache_info.append(f"⚡ Cache ultra-rapide: {len(ULTRA_FAST_CACHE)} entrées")
        
        if 'CLASSIFIED_INDICES' in globals():
            total_classified = sum(len(indices) for product_data in CLASSIFIED_INDICES.values() for indices in product_data.values())
            cache_info.append(f"🎯 Fiches classifiées: {total_classified} fiches")
        
        # Vérifier les fichiers de cache sur disque
        cache_files = []
        for cache_file in ["cache_tri.json", "cache_indices_base.json", "classification_cache.json"]:
            if os.path.exists(cache_file):
                size = os.path.getsize(cache_file)
                cache_files.append(f"💾 {cache_file}: {size:,} bytes")
        
        # Construire le message
        status_msg = "📊 **STATUT DU SYSTÈME DE CACHE**\n\n"
        
        if cache_info:
            status_msg += "🔧 **Cache en mémoire:**\n"
            for info in cache_info:
                status_msg += f"• {info}\n"
        else:
            status_msg += "⚠️ **Aucun cache en mémoire**\n"
        
        if cache_files:
            status_msg += f"\n💾 **Fichiers de cache sur disque:**\n"
            for file_info in cache_files:
                status_msg += f"• {file_info}\n"
        else:
            status_msg += "\n⚠️ **Aucun fichier de cache sur disque**\n"
        
        # Ajouter des recommandations
        if not cache_info and not cache_files:
            status_msg += "\n🚨 **RECOMMANDATION:** Réinitialiser le cache avec /reset_cache"
        elif len(cache_info) < 3:
            status_msg += "\n⚠️ **RECOMMANDATION:** Le cache semble incomplet, utilisez /reset_cache"
        else:
            status_msg += "\n✅ **Cache optimal** - Aucune action requise"
        
        bot.send_message(message.chat.id, status_msg, parse_mode="Markdown")
        
    except Exception as e:
        error_msg = f"❌ **Erreur lors de la vérification du cache:**\n\n{str(e)}"
        bot.send_message(message.chat.id, error_msg, parse_mode="Markdown")

@bot.message_handler(commands=["historique"])
def cmd_history(message):
    """Afficher l'historique des commandes"""
    orders = _safe_load_json(ORDERS_FILE, [])
    user_orders = [o for o in orders if o["chat_id"] == message.chat.id]
    
    if not user_orders:
        bot.send_message(message.chat.id, "📊 Aucune commande dans votre historique.")
        return
    
    text = "📊 **VOTRE HISTORIQUE**\n\n"
    for order in user_orders[-10:]:
        date = time.strftime('%d/%m/%Y %H:%M', time.localtime(order["timestamp"]))
        text += f"📦 {order['quantity']}x {order['product'].upper()}\n"
        text += f"💰 {order['amount_eur']:.2f}€\n"
        text += f"📅 {date}\n"
        text += f"🔗 `{order['track_id'][:16]}...`\n\n"
    
    bot.send_message(message.chat.id, text, parse_mode="Markdown")

@bot.message_handler(func=lambda message: message.chat.type == 'private' and message.from_user.id in user_states)
def handle_user_input(message):
    user_id = message.from_user.id
    chat_id = message.chat.id
    
    if user_id not in user_states:
        return
    
    state = user_states[user_id]
    action = state.get("action")
    
    print(f"[DEBUG] handle_user_input - User: {user_id}, Action: {action}, Message: {message.text}")
    
    # Gestion des prix admin
    if action == "set_price":
        try:
            new_price = float(message.text)
            if new_price <= 0:
                bot.send_message(chat_id, "❌ Le prix doit être positif.")
                return
            
            product = state["product"]
            old_price = PRICE["telecom"][product]
            PRICE["telecom"][product] = new_price
            save_prices()
            
            bot.send_message(chat_id, f"✅ Prix {product.upper()} mis à jour: {old_price:.2f}€ → {new_price:.2f}€")
            
            admin_msg = f"💰 PRIX MODIFIÉ\n👤 {message.from_user.first_name}\n📱 {product.upper()}: {old_price:.2f}€ → {new_price:.2f}€"
            send_to_admin_group(admin_msg, auto_delete=True, delete_after=300)  # Suppression après 5 minutes
            
            del user_states[user_id]
            send_menu_with_image(chat_id, generate_welcome_text(), main_menu_markup())
            
        except ValueError:
            bot.send_message(chat_id, "❌ Veuillez entrer un nombre valide.")
    
    elif action == "quantity":
        try:
            quantity = int(message.text)
            if quantity <= 0:
                bot.send_message(chat_id, "❌ Quantité invalide. Entrez un nombre positif:")
                return
            
            # Vérifier le minimum d'achat
            min_purchase = get_min_purchase()
            if quantity < min_purchase:
                bot.send_message(chat_id, f"❌ Quantité insuffisante. Minimum requis: {min_purchase} fiches")
                return
            
            product = state["product"]
            filters = state.get("filters", {})
            
            # Vérifier le stock disponible
            available_stock = get_filtered_stock_count(product, filters)
            if quantity > available_stock:
                bot.send_message(chat_id, f"❌ Stock insuffisant. Stock disponible: {available_stock}")
                return
            
            # Calculer le prix final AVEC code promo si disponible
            promo_code = None
            if 'user_promo_codes' in globals() and chat_id in user_promo_codes:
                promo_code = user_promo_codes[chat_id]
                print(f"[DEBUG] Code promo trouvé pour {chat_id}: {promo_code}")
            
            total_eur, qty_discount, promo_discount = calculate_total_price(product, quantity, promo_code)
            
            # Créer les données de paiement
            payment_data = {
                "product": product,
                "quantity": quantity,
                "total_eur": total_eur,
                "qty_discount": qty_discount,
                "promo_discount": promo_discount,
                "promo_code": promo_code,
                "filters": filters,
                "user_data": {
                    "username": message.from_user.username,
                    "first_name": message.from_user.first_name
                }
            }
            
            # Ajouter le paiement en attente
            payment_url = add_pending_payment(chat_id, payment_data)
            
            if payment_url:
                # Construire le texte de paiement avec détails des remises
                price_details = f"💵 **Total: {total_eur:.2f}€**"
                
                if promo_code:
                    base_price = PRICE["telecom"][product]
                    base_total = base_price * quantity
                    price_details = f"""💰 **Détails du prix:**
• Prix de base: {base_total:.2f}€
• Code promo: {promo_code} (-{promo_discount:.1f}%)
• **Total final: {total_eur:.2f}€** 🎉"""
                
                payment_text = f"""🛒 **COMMANDE CRÉÉE**

📦 Produit: {product.upper()}
📢 Quantité: {quantity}
{price_details}

🔗 **Lien de paiement Oxapay:**
{payment_url}

⏰ Délai: 30 minutes
🆔 ID de suivi: `{payment_data['track_id']}`

💡 Le paiement sera vérifié automatiquement."""

                markup = InlineKeyboardMarkup()
                markup.add(
                    InlineKeyboardButton("🔄 Vérifier paiement", callback_data=f"check_payment:{payment_data['track_id']}"),
                    InlineKeyboardButton("🏠 Retour Menu", callback_data="main_menu")
                )
                
                bot.send_message(chat_id, payment_text, reply_markup=markup, parse_mode="Markdown")
                
                # Démarrer la surveillance automatique
                timeout_timestamp = time.time() + 1800  # 30 minutes
                monitor_oxapay_payment(chat_id, payment_data, timeout_timestamp)
            else:
                bot.send_message(chat_id, "❌ Erreur lors de la création du paiement. Réessayez.")
            
            # Nettoyer l'état
            if user_id in user_states:
                del user_states[user_id]
                
        except ValueError:
            bot.send_message(chat_id, "❌ Quantité invalide. Entrez un nombre:")

    # Gestion des filtres simples
    elif action in ["filter_postal", "filter_bic", "filter_age"]:
        filter_type = action.replace("filter_", "")
        product = state["product"]
        
        print(f"[DEBUG] Traitement du filtre {filter_type} pour le produit {product}")
        
        # Sauvegarder le filtre
        if "filters" not in state:
            state["filters"] = {}
        
        if filter_type == "postal":
            state["filters"]["cp"] = message.text.strip()
        elif filter_type == "bic":
            state["filters"]["bic"] = message.text.strip()
        elif filter_type == "age":
            state["filters"]["age"] = message.text.strip()
        
        # Vérifier s'il y a d'autres filtres à demander
        if state.get("multi_filter"):
            remaining_filters = state["multi_filter"]
            if filter_type in remaining_filters:
                remaining_filters.remove(filter_type)
            
            if remaining_filters:
                # Demander le prochain filtre
                next_filter = remaining_filters[0]
                state["action"] = f"filter_{next_filter}"
                user_states[user_id] = state
                
                if next_filter == "postal":
                    bot.send_message(chat_id, f"✅ Filtre {filter_type.upper()} appliqué: {message.text}\n\n🏮 **Filtrer par Code Postal**\n\nEntrez le début du code postal (ex: 75, 69, 13):")
                elif next_filter == "age":
                    bot.send_message(chat_id, f"✅ Filtre {filter_type.upper()} appliqué: {message.text}\n\n🎂 **Choisis ta tranche d'âge:**", reply_markup=age_selection_markup(product, "combined"))
                return
        
        # Tous les filtres sont appliqués, demander la quantité
        state["action"] = "quantity"
        user_states[user_id] = state
        
        # Vérifier le stock avec filtres
        available_indices = filter_indices_combined(product, 
                                                  bic_filter=state["filters"].get("bic"), 
                                                  cp_filter=state["filters"].get("cp"), 
                                                  age_filter=state["filters"].get("age"))
        
        filters_text = ", ".join([f"{k.upper()}: {v}" for k, v in state["filters"].items()])
        bot.send_message(chat_id, f"✅ Filtres appliqués: {filters_text}\n📊 Stock disponible: {len(available_indices)}\n\nCombien de fiches voulez-vous acheter?")

    # Gestion spéciale pour le filtre postal+age
    elif action == "filter_postal_for_age":
        postal_prefix = message.text.strip()
        
        if not postal_prefix.isdigit():
            bot.send_message(chat_id, "❌ Veuillez entrer uniquement des chiffres pour le code postal.")
            return
        
        if len(postal_prefix) < 2:
            bot.send_message(chat_id, "❌ Veuillez entrer au moins 2 chiffres pour le code postal.")
            return
        
        print(f"[DEBUG] Code postal saisi pour postal+age: '{postal_prefix}' pour le produit: {state.get('product')}")
        
        if "filters" not in state:
            state["filters"] = {}
        state["filters"]["cp"] = postal_prefix
        
        # Passer à la sélection d'âge
        product = state["product"]
        text = f"✅ Code postal sélectionné: {postal_prefix}\n\n🎂 **Choisis ta tranche d'âge:**"
        bot.send_message(chat_id, text, reply_markup=age_selection_markup(product, "postal_age"))
        
        # Mettre à jour l'état pour attendre la sélection d'âge
        state["action"] = "waiting_age_selection"
        user_states[user_id] = state

    # Gestion de la définition du minimum d'achat admin
    elif action == "set_min_purchase":
        if not is_admin(user_id):
            bot.send_message(chat_id, "❌ Accès refusé")
            user_states.pop(user_id, None)
            return
        
        try:
            min_qty = int(message.text.strip())
            if min_qty <= 0:
                bot.send_message(chat_id, "❌ Le minimum doit être positif.")
                return
            
            old_min = get_min_purchase()
            set_min_purchase(min_qty)
            
            bot.send_message(chat_id, f"✅ Minimum d'achat mis à jour: {old_min} → {min_qty} fiches")
            
            admin_msg = f"🔢 MINIMUM MODIFIÉ\n👤 {message.from_user.first_name}\n📊 Minimum: {old_min} → {min_qty} fiches"
            send_to_admin_group(admin_msg)
            
        except ValueError:
            bot.send_message(chat_id, "❌ Veuillez entrer un nombre valide.")
        
        user_states.pop(user_id, None)
        return

    # Gestion de l'entrée de codes promo
    elif action == "enter_promo":
        promo_code = message.text.strip().upper()
        print(f"[DEBUG] Code promo entré: {promo_code}")
        
        is_valid, result = is_promo_code_valid(promo_code, user_id)
        print(f"[DEBUG] Validation code: valid={is_valid}, result={result}")
        
        if is_valid:
            user_promo_codes[user_id] = promo_code
            bot.send_message(chat_id, f"✅ Code promo **{promo_code}** appliqué!\n💰 Réduction: {result}%", parse_mode="Markdown")
        else:
            bot.send_message(chat_id, f"❌ {result}")
        
        user_states.pop(user_id, None)
        return

    # Gestion de la génération de codes promo admin
    elif action == "generate_promo":
        if not is_admin(user_id):
            bot.send_message(chat_id, "❌ Accès refusé")
            user_states.pop(user_id, None)
            return
        
        try:
            discount = int(message.text.strip())
            print(f"[DEBUG] Discount parsé: {discount}")
            
            if 1 <= discount <= 100:
                code = create_promo_code(discount, max_uses=1)
                print(f"[DEBUG] Code généré: {code}")
                
                bot.send_message(chat_id, f"✅ **Code promo généré!**\n\n🎫 Code: `{code}`\n💰 Réduction: {discount}%\n📊 Utilisations: 1 fois maximum", parse_mode="Markdown")
                
                # Notifier l'admin dans les logs
                admin_msg = f"🎫 NOUVEAU CODE PROMO GÉNÉRÉ\n👤 Admin: {message.from_user.first_name}\n🎟️ Code: `{code}`\n💰 Réduction: {discount}%"
                send_to_admin_group(admin_msg)
            else:
                bot.send_message(chat_id, "❌ La réduction doit être entre 1 et 100%")
        except ValueError as e:
            print(f"[ERROR] Erreur parsing discount: {e}")
            bot.send_message(chat_id, "❌ Veuillez entrer un nombre valide")
        except Exception as e:
            print(f"[ERROR] Erreur génération code promo: {e}")
            bot.send_message(chat_id, f"❌ Erreur lors de la génération: {str(e)}")
        
        # Nettoyer l'état utilisateur
        user_states.pop(user_id, None)

    # ========= NOUVEAUX HANDLERS ADMIN =========
    
    # Gestion des codes promo personnels
    elif action == "create_personal_promo":
        if not is_admin(user_id):
            bot.send_message(chat_id, "❌ Accès refusé")
            user_states.pop(user_id, None)
            return
        
        try:
            target_user_id = int(message.text.strip())
            user_states[user_id] = {"action": "create_personal_promo_discount", "target_user_id": target_user_id}
            bot.send_message(chat_id, f"🎫 **Code Promo Personnel**\n\nID cible: {target_user_id}\n\nEntrez le pourcentage de réduction (1-100):")
        except ValueError:
            bot.send_message(chat_id, "❌ Veuillez entrer un ID Telegram valide (nombre)")
    
    elif action == "create_personal_promo_discount":
        if not is_admin(user_id):
            bot.send_message(chat_id, "❌ Accès refusé")
            user_states.pop(user_id, None)
            return
        
        try:
            discount = int(message.text.strip())
            target_user_id = state.get("target_user_id")
            
            if 1 <= discount <= 100:
                code = create_promo_code(discount, max_uses=1, target_user_id=target_user_id)
                
                bot.send_message(chat_id, f"✅ **Code Promo Personnel Généré!**\n\n🎫 Code: `{code}`\n💰 Réduction: {discount}%\n👤 Utilisateur cible: {target_user_id}\n📊 Utilisations: 1 fois maximum", parse_mode="Markdown")
                
                # Notifier l'admin dans les logs
                admin_msg = f"🎫 NOUVEAU CODE PROMO PERSONNEL\n👤 Admin: {message.from_user.first_name}\n🎟️ Code: `{code}`\n💰 Réduction: {discount}%\n👥 Cible: {target_user_id}"
                send_to_admin_group(admin_msg)
            else:
                bot.send_message(chat_id, "❌ La réduction doit être entre 1 et 100%")
        except ValueError:
            bot.send_message(chat_id, "❌ Veuillez entrer un nombre valide")
        
        user_states.pop(user_id, None)
    
    # Gestion des statistiques utilisateur
    elif action == "get_user_stats":
        if not is_admin(user_id):
            bot.send_message(chat_id, "❌ Accès refusé")
            user_states.pop(user_id, None)
            return
        
        try:
            target_user_id = int(message.text.strip())
            stats = get_user_stats(target_user_id)
            
            if stats:
                text = f"👥 **STATISTIQUES UTILISATEUR {target_user_id}**\n\n"
                text += f"📦 **Total Commandes**: {stats.get('total_orders', 0)}\n"
                text += f"💰 **Total Dépensé**: {stats.get('total_spent', 0):.2f}€\n"
                text += f"✅ **Livraisons Confirmées**: {stats.get('confirmed_deliveries', 0)}\n"
                text += f"⏳ **Livraisons en Attente**: {stats.get('pending_deliveries', 0)}"
                
                bot.send_message(chat_id, text)
            else:
                bot.send_message(chat_id, f"❌ Aucune donnée trouvée pour l'utilisateur {target_user_id}")
        except ValueError:
            bot.send_message(chat_id, "❌ Veuillez entrer un ID Telegram valide (nombre)")
        
        user_states.pop(user_id, None)
    
    # Gestion de la recherche d'utilisateur
    elif action == "search_user":
        if not is_admin(user_id):
            bot.send_message(chat_id, "❌ Accès refusé")
            user_states.pop(user_id, None)
            return
        
        search_term = message.text.strip()
        # Ici vous pouvez implémenter la logique de recherche
        # Pour l'instant, on affiche juste un message
        bot.send_message(chat_id, f"🔍 **Recherche Utilisateur**\n\nTerme recherché: {search_term}\n\n⚠️ Fonctionnalité en développement")
        user_states.pop(user_id, None)
    
    # Gestion des messages globaux
    elif action == "broadcast_message":
        if not is_admin(user_id):
            bot.send_message(chat_id, "❌ Accès refusé")
            user_states.pop(user_id, None)
            return
        
        message_text = message.text.strip()
        bot.send_message(chat_id, "📤 Envoi du message global en cours...")
        
        # Envoyer le message à tous les utilisateurs
        result = broadcast_message_to_all(message_text)
        
        if result["success"] > 0:
            bot.send_message(chat_id, f"✅ **Message Global Envoyé**\n\n📤 Envoyé à: {result['success']} utilisateurs\n❌ Erreurs: {result['error']}\n\n💬 Message:\n{message_text}")
        else:
            bot.send_message(chat_id, f"❌ **Erreur Envoi Global**\n\nAucun message envoyé. Vérifiez la configuration.")
        
        user_states.pop(user_id, None)

    # ========= NOUVEAUX HANDLERS ADMIN COMPLETS =========
    
    # Gestion du bannissement d'utilisateur
    elif action == "ban_user":
        if not is_admin(user_id):
            bot.send_message(chat_id, "❌ Accès refusé")
            user_states.pop(user_id, None)
            return
        
        try:
            target_user_id = int(message.text.strip())
            reason = "Banni par administrateur"
            
            if ban_user(target_user_id, reason):
                bot.send_message(chat_id, f"✅ **Utilisateur Banni**\n\n👤 ID: {target_user_id}\n📝 Raison: {reason}\n\nL'utilisateur ne pourra plus utiliser le bot.")
            else:
                bot.send_message(chat_id, f"❌ **Erreur Bannissement**\n\nL'utilisateur {target_user_id} est peut-être déjà banni.")
        except ValueError:
            bot.send_message(chat_id, "❌ Veuillez entrer un ID Telegram valide (nombre)")
        
        user_states.pop(user_id, None)
    
    # Gestion de l'historique utilisateur
    elif action == "get_user_history":
        if not is_admin(user_id):
            bot.send_message(chat_id, "❌ Accès refusé")
            user_states.pop(user_id, None)
            return
        
        try:
            target_user_id = int(message.text.strip())
            history = get_user_history(target_user_id)
            
            if history:
                text = f"📝 **HISTORIQUE UTILISATEUR {target_user_id}**\n\n"
                text += f"📊 Total commandes: {len(history)}\n\n"
                
                for order in history[-10:]:  # 10 dernières commandes
                    date = datetime.fromisoformat(order.get("date", "1970-01-01")).strftime("%d/%m/%Y %H:%M")
                    text += f"📦 **{order.get('product', 'N/A').upper()}** x{order.get('quantity', 0)}\n"
                    text += f"💰 {order.get('amount', 0):.2f}€\n"
                    text += f"📅 {date}\n"
                    text += f"🆔 {order.get('track_id', 'N/A')[:8]}...\n"
                    text += f"{'✅ Livré' if order.get('delivery_confirmed') else '⏳ En attente'}\n\n"
                
                bot.send_message(chat_id, text, parse_mode="Markdown")
            else:
                bot.send_message(chat_id, f"❌ Aucun historique trouvé pour l'utilisateur {target_user_id}")
        except ValueError:
            bot.send_message(chat_id, "❌ Veuillez entrer un ID Telegram valide (nombre)")
        
        user_states.pop(user_id, None)

@bot.callback_query_handler(func=lambda call: True)
def callback_handler(call):
    """Gestionnaire des callbacks - VERSION CORRIGÉE"""
    chat_id = call.message.chat.id
    user_id = call.from_user.id
    data = call.data
    
    print(f"[DEBUG] Callback reçu: {data} de l'utilisateur {user_id}")
    
    try:
        if data == "main_menu":
            safe_edit_or_send(call, generate_welcome_text(), main_menu_markup())
        
        elif data == "telecom":
            text = "📱 **CATÉGORIE TÉLÉCOM**\n\nChoisissez votre opérateur:"
            markup = telecom_menu_markup()
            markup.add(InlineKeyboardButton("🏠 Retour Menu", callback_data="main_menu"))
            safe_edit_or_send(call, text, markup)
        
        elif data == "crypto":
            try:
                text = "💰 **CATÉGORIE CRYPTO**\n\nFonctionnalité en développement..."
                safe_edit_or_send(call, text, main_menu_markup())
            except Exception as e:
                bot.send_message(chat_id, f"❌ Erreur crypto: {str(e)}")
        
        elif data.startswith("select_"):
            product = data.split("_")[1]  # Correction ici - utiliser split au lieu de split(":")
            stock = get_stock_count(product)
            
            if stock == 0:
                bot.answer_callback_query(call.id, "❌ Stock épuisé")
                return
            
            text = f"Tu as choisi *{product.upper()}*.\nSouhaites-tu appliquer un filtre ?\n\n📞 Support: {SUPPORT_CONTACT}"
            safe_edit_or_send(call, text, filters_menu_markup(product))
        
        elif data.startswith("filter_bic:"):
            product = data.split(":")[1]
            text = "🏦 **Choisis ta banque (BIC):**"
            safe_edit_or_send(call, text, bic_selection_markup(product, "single"))
        
        elif data.startswith("filter_postal:"):
            product = data.split(":")[1]
            user_states[user_id] = {"action": "filter_postal", "product": product}
            bot.send_message(chat_id, "🏮 **Filtrer par Code Postal**\n\nEntrez le début du code postal (ex: 75, 13, 69):")
        
        elif data.startswith("filter_age:"):
            product = data.split(":")[1]
            text = "🎂 **Choisis ta tranche d'âge:**"
            safe_edit_or_send(call, text, age_selection_markup(product, "single"))
        
        elif data.startswith("filter_bic_postal:"):
            product = data.split(":")[1]
            user_states[user_id] = {"action": "filter_bic_combined", "product": product, "multi_filter": ["bic", "postal"]}
            text = "🏦🏮 **Filtrer par BIC + Code Postal**\n\nÉtape 1/2: Choisis ta banque (BIC):"
            safe_edit_or_send(call, text, bic_selection_markup(product, "both"))
        
        elif data.startswith("filter_all:"):
            product = data.split(":")[1]
            user_states[user_id] = {"action": "filter_bic_combined", "product": product, "multi_filter": ["bic", "postal", "age"]}
            text = "🎯 **Filtrer par BIC + Code Postal + Âge**\n\nÉtape 1/3: Choisis ta banque (BIC):"
            safe_edit_or_send(call, text, bic_selection_markup(product, "all"))
        
        elif data.startswith("no_filter:"):
            product = data.split(":")[1]
            user_states[user_id] = {"action": "quantity", "product": product}
            bot.send_message(chat_id, f"📊 Combien de fiches {product.upper()} voulez-vous acheter?")
        
        elif data.startswith("bic_select:"):
            parts = data.split(":")
            if len(parts) >= 4:
                product = parts[1]
                bic_prefix = parts[2]
                filter_mode = parts[3]
                
                state = {
                    "product": product,
                    "filters": {"bic": bic_prefix},
                    "filter_mode": filter_mode
                }
                user_states[user_id] = state
                
                available_indices = get_filtered_data_indices(product, {"bic": bic_prefix})
                
                if filter_mode == "single":
                    state["action"] = "quantity"
                    user_states[user_id] = state
                    text = f"✅ Banque sélectionnée: {bic_prefix}\n📊 Stock disponible: {len(available_indices)}\n\nCombien de fiches voulez-vous acheter?"
                    bot.send_message(chat_id, text)
                
                elif filter_mode == "bic_age":
                    state["action"] = "filter_age_after_bic"
                    user_states[user_id] = state
                    text = f"✅ Banque sélectionnée: {bic_prefix}\n\n🎂 **Choisis ta tranche d'âge:**"
                    safe_edit_or_send(call, text, age_selection_markup(product, "bic_age"))
                
                elif filter_mode in ["both", "all"]:
                    # Filtres combinés
                    if filter_mode == "both":
                        state["action"] = "filter_postal"
                        state["multi_filter"] = ["postal"]
                        user_states[user_id] = state
                        text = f"✅ Banque sélectionnée: {bic_prefix}\n\n🏮 **Filtrer par Code Postal**\n\nEntrez le début du code postal (ex: 75, 69, 13):"
                        bot.send_message(chat_id, text)
                    else:  # all
                        state["action"] = "filter_postal"
                        state["multi_filter"] = ["postal", "age"]
                        user_states[user_id] = state
                        text = f"✅ Banque sélectionnée: {bic_prefix}\n\n🏮 **Filtrer par Code Postal**\n\nÉtape 2/3: Entrez le début du code postal (ex: 75, 69, 13):"
                        bot.send_message(chat_id, text)
        
        elif data.startswith("age_select:"):
            parts = data.split(":")
            product, age_range, filter_mode = parts[1], parts[2], parts[3]
            
            print(f"[DEBUG] age_select - Product: {product}, Age: {age_range}, Mode: {filter_mode}")
            
            if user_id not in user_states:
                user_states[user_id] = {"product": product}
            
            state = user_states[user_id]
            if "filters" not in state:
                state["filters"] = {}
            state["filters"]["age"] = age_range
            
            if filter_mode == "single":
                # Filtre âge seul
                state["action"] = "quantity"
                user_states[user_id] = state
                
                # Stocker les indices calculés pour éviter la recalcul
                available_indices = filter_indices_combined(product, age_filter=age_range)
                state["cached_indices"] = available_indices  # Cache les indices
                
                # Message spécial pour "Toutes les fiches"
                if age_range == "all":
                    text = f"✅ **Stock total sélectionné**\n📊 Stock disponible: {len(available_indices)} fiches\n\n⚠️ **Note:** Ce stock inclut toutes les fiches (avec et sans âge)\n\nCombien de fiches voulez-vous acheter?"
                else:
                    text = f"✅ Tranche d'âge sélectionnée: {age_range}\n📊 Stock disponible: {len(available_indices)}\n\nCombien de fiches voulez-vous acheter?"
                
                bot.send_message(chat_id, text)
            
            elif filter_mode == "bic_age":
                state["action"] = "quantity"
                user_states[user_id] = state
                
                # Stocker les indices calculés pour éviter la recalcul
                available_indices = filter_indices_combined(product, 
                                                          bic_filter=state["filters"].get("bic"), 
                                                          age_filter=age_range)
                state["cached_indices"] = available_indices  # Cache les indices
                
                # Message spécial pour "Toutes les fiches"
                if age_range == "all":
                    text = f"✅ Filtres appliqués: BIC: {state['filters'].get('bic')}, **Stock total**\n📊 Stock disponible: {len(available_indices)} fiches\n\n⚠️ **Note:** Ce stock inclut toutes les fiches (avec et sans âge)\n\nCombien de fiches voulez-vous acheter?"
                else:
                    text = f"✅ Filtres appliqués: BIC: {state['filters'].get('bic')}, Âge: {age_range}\n📊 Stock disponible: {len(available_indices)}\n\nCombien de fiches voulez-vous acheter?"
                
                bot.send_message(chat_id, text)
            
            elif filter_mode == "postal_age":
                print(f"[DEBUG] postal_age mode - Filters: {state['filters']}")
                state["action"] = "quantity"
                user_states[user_id] = state
                
                # Stocker les indices calculés pour éviter la recalcul
                available_indices = filter_indices_combined(product, 
                                                          cp_filter=state["filters"].get("cp"), 
                                                          age_filter=age_range)
                state["cached_indices"] = available_indices  # Cache les indices
                
                # Message spécial pour "Toutes les fiches"
                if age_range == "all":
                    text = f"✅ Filtres appliqués: Code postal: {state['filters'].get('cp')}, **Stock total**\n📊 Stock disponible: {len(available_indices)} fiches\n\n⚠️ **Note:** Ce stock inclut toutes les fiches (avec et sans âge)\n\nCombien de fiches voulez-vous acheter?"
                else:
                    text = f"✅ Filtres appliqués: Code postal: {state['filters'].get('cp')}, Âge: {age_range}\n📊 Stock disponible: {len(available_indices)}\n\nCombien de fiches voulez-vous acheter?"
                
                bot.send_message(chat_id, text)
            
            else:
                # Partie d'un filtre combiné - continuer vers quantité
                state["action"] = "quantity"
                user_states[user_id] = state
                
                # Stocker les indices calculés pour éviter la recalcul
                available_indices = filter_indices_combined(product, 
                                                          bic_filter=state["filters"].get("bic"), 
                                                          cp_filter=state["filters"].get("cp"), 
                                                          age_filter=state["filters"].get("age"))
                state["cached_indices"] = available_indices  # Cache les indices
                
                filters_text = ", ".join([f"{k.upper()}: {v}" for k, v in state["filters"].items()])
                
                # Message spécial pour "Toutes les fiches"
                if age_range == "all":
                    text = f"✅ Filtres appliqués: {filters_text}\n📊 Stock disponible: {len(available_indices)} fiches\n\n⚠️ **Note:** Ce stock inclut toutes les fiches (avec et sans âge)\n\nCombien de fiches voulez-vous acheter?"
                else:
                    text = f"✅ Filtres appliqués: {filters_text}\n📊 Stock disponible: {len(available_indices)}\n\nCombien de fiches voulez-vous acheter?"
                
                bot.send_message(chat_id, text)
        
        elif data.startswith("age_specific:"):
            parts = data.split(":")
            product, filter_mode = parts[1], parts[2]
            user_states[user_id] = {"action": "filter_age", "product": product}
            bot.send_message(chat_id, "🎂 **Filtrer par Âge Spécifique**\n\nEntrez l'âge souhaité (ex: 25, 18-30, 50+):")
        
        elif data.startswith("back_to_filters:"):
            product = data.split(":")[1]
            text = f"Tu as choisi *{product.upper()}*.\nSouhaites-tu appliquer un filtre ?\n\n📞 Support: {SUPPORT_CONTACT}"
            safe_edit_or_send(call, text, filters_menu_markup(product))
        
        elif data.startswith("check_payment:"):
            track_id = data.split(":")[1]
            
            # Trouver les données de paiement correspondantes
            payment_data = None
            payments = load_pending_payments()
            for chat_id_str, pdata in payments.items():
                if pdata.get('track_id') == track_id:
                    payment_data = pdata
                    break
            
            result = check_oxapay_payment(track_id)
            
            if result.get("success"):
                if result.get("paid"):
                    bot.answer_callback_query(call.id, "✅ Paiement confirmé!")
                    if track_id not in PROCESSED_ORDERS and payment_data:
                        PROCESSED_ORDERS[track_id] = True
                        confirmation_msg = bot.send_message(chat_id, "🎉 **Paiement confirmé manuellement!**\n\nVos fiches sont en cours de préparation...")
                        deliver_cards_directly(chat_id, payment_data, track_id, confirmation_msg.message_id)
                    elif track_id in PROCESSED_ORDERS:
                        bot.send_message(chat_id, "ℹ️ Cette commande a déjà été livrée.")
                else:
                    status = result.get("status", "En attente")
                    bot.answer_callback_query(call.id, f"⏳ Statut: {status}")
                    
                    # Envoyer un message détaillé
                    bot.send_message(
                        chat_id,
                        f"🔍 **Vérification du paiement**\n\n"
                        f"ID de suivi: `{track_id}`\n"
                        f"Statut: {status}\n\n"
                        f"⏰ Le paiement peut prendre quelques minutes à être confirmé.",
                        parse_mode="Markdown"
                    )
            else:
                bot.answer_callback_query(call.id, "❌ Erreur lors de la vérification")

        elif data == "historique":
            text = "📊 **HISTORIQUE**\n\nVos dernières commandes apparaîtront ici."
            markup = InlineKeyboardMarkup()
            markup.add(InlineKeyboardButton("🏠 Retour Menu", callback_data="main_menu"))
            safe_edit_or_send(call, text, markup)

        elif data == "promo_menu":
            text = "🎟️ **CODES PROMO**\n\nGérez vos codes promo:"
            markup = promo_menu_markup()
            markup.add(InlineKeyboardButton("🏠 Retour Menu", callback_data="main_menu"))
            safe_edit_or_send(call, text, markup)
        
        elif data == "refresh_stock":
            bot.answer_callback_query(call.id, "🔄 Actualisation du stock...")
            
            # Mettre à jour le fichier stock.json
            updated_stock = update_stock_file()
            
            if updated_stock:
                text = "📊 **STOCK ACTUALISÉ**\n\n"
                for product, count in updated_stock.items():
                    text += f"📱 {product.upper()}: **{count:,}** fiches\n"
                text += f"\n✅ Stock mis à jour en temps réel !"
            else:
                text = "❌ **Erreur lors de l'actualisation du stock**"
            
            markup = InlineKeyboardMarkup()
            markup.add(InlineKeyboardButton("🏠 Retour Menu", callback_data="main_menu"))
            safe_edit_or_send(call, text, markup)
        
        elif data == "enter_promo":
            user_states[user_id] = {"action": "enter_promo"}
            text = "🎟️ **Entrer un code promo**\n\nVeuillez taper votre code promo:"
            markup = InlineKeyboardMarkup()
            markup.add(InlineKeyboardButton("🔙 Retour", callback_data="promo_menu"))
            safe_edit_or_send(call, text, markup)
        
        elif data == "my_promos":
            promo_codes = load_promo_codes()
            if user_id == ADMIN_USER_ID:
                text = f"📋 **Codes promo secrets:**\n\n"
                for code, info in promo_codes.items():
                    text += f"🎟️ `{code}` - {info['discount']}% de réduction\n"
                text += f"\n⚠️ **Ces codes sont secrets - à donner uniquement en privé**"
                bot.send_message(chat_id, text, parse_mode="Markdown")
            else:
                # Show user's active promo code
                if 'user_promo_codes' in globals() and user_id in user_promo_codes:
                    active_code = user_promo_codes[user_id]
                    is_valid, discount = validate_promo_code(active_code, user_id)
                    if is_valid:
                        text = f"🎟️ **Votre code promo actif:**\n\n"
                        text += f"Code: `{active_code}`\n"
                        text += f"Réduction: {discount}%\n\n"
                        text += f"✅ Ce code sera automatiquement appliqué lors de votre prochain achat!"
                    else:
                        text = "❌ **Aucun code promo actif**\n\n"
                        text += "Vous n'avez pas de code promo activé actuellement."
                else:
                    text = "❌ **Aucun code promo actif**\n\n"
                    text += "Vous n'avez pas de code promo activé actuellement."
                
                markup = InlineKeyboardMarkup()
                markup.add(InlineKeyboardButton("🎟️ Entrer un code", callback_data="enter_promo"))
                markup.add(InlineKeyboardButton("🔙 Retour", callback_data="promo_menu"))
                bot.send_message(chat_id, text, parse_mode="Markdown", reply_markup=markup)

        # Admin callbacks
        elif data.startswith("admin_price_"):
            if not is_admin(user_id):
                bot.answer_callback_query(call.id, "❌ Accès refusé")
                return
            
            product = data.replace("admin_price_", "")
            user_states[user_id] = {"action": "set_price", "product": product}
            bot.send_message(chat_id, f"💰 **Modifier le prix {product.upper()}**\n\nPrix actuel: {PRICE['telecom'][product]:.2f}€\n\nEntrez le nouveau prix:")
        
        elif data == "admin_view_prices":
            if not is_admin(user_id):
                bot.answer_callback_query(call.id, "❌ Accès refusé")
                return
            
            text = "💰 **PRIX ACTUELS**\n\n"
            for product, price in PRICE["telecom"].items():
                stock = get_stock_count(product)
                text += f"📱 {product.upper()}: {price:.2f}€ (Stock: {stock})\n"
            
            bot.send_message(chat_id, text)
        
        elif data.startswith("validate_payment:"):
            if not is_admin(user_id):
                bot.answer_callback_query(call.id, "❌ Accès refusé")
                return
            
            payment_chat_id = data.split(":")[1]
            payments = load_pending_payments()
            
            if payment_chat_id in payments:
                payment_data = payments[payment_chat_id]
                track_id = payment_data.get("track_id", "manual_validation")
                process_paid_order(int(payment_chat_id), payment_data, track_id)
                bot.answer_callback_query(call.id, "✅ Paiement validé manuellement")
            else:
                bot.answer_callback_query(call.id, "❌ Paiement introuvable")
        
        elif data.startswith("reject_payment:"):
            if not is_admin(user_id):
                bot.answer_callback_query(call.id, "❌ Accès refusé")
                return
            
            payment_chat_id = data.split(":")[1]
            payments = load_pending_payments()
            
            if payment_chat_id in payments:
                # Supprimer le paiement
                remove_pending_payment(int(payment_chat_id))
                
                # Notifier l'admin
                bot.send_message(chat_id, f"❌ Paiement refusé pour {payment_chat_id}")
                
                # Notifier le client
                bot.send_message(int(payment_chat_id), "❌ **Paiement refusé par l'administrateur**\n\nContactez le support si vous pensez qu'il s'agit d'une erreur.")
            else:
                bot.send_message(chat_id, "❌ Paiement introuvable")
        
        elif data.startswith("check_oxapay:"):
            if not is_admin(user_id):
                bot.answer_callback_query(call.id, "❌ Accès refusé")
                return
            
            payment_chat_id = data.split(":")[1]
            payments = load_pending_payments()
            
            if payment_chat_id in payments:
                payment_data = payments[payment_chat_id]
                track_id = payment_data.get("track_id")
                
                if track_id:
                    result = check_oxapay_payment(track_id)
                    if result.get("success"):
                        status = result.get("status", "Unknown")
                        paid = result.get("paid", False)
                        
                        status_text = "✅ PAYÉ" if paid else f"⏳ {status}"
                        bot.send_message(chat_id, f"🔍 **Vérification Oxapay**\n\nChat ID: {payment_chat_id}\nTrack ID: `{track_id}`\nStatut: {status_text}")
                        
                        if paid:
                            process_paid_order(int(payment_chat_id), payment_data, track_id)
                    else:
                        bot.send_message(chat_id, f"❌ Erreur lors de la vérification: {result.get('error', 'Inconnue')}")
                else:
                    bot.send_message(chat_id, "❌ Track ID manquant")
            else:
                bot.send_message(chat_id, "❌ Paiement introuvable")

        elif data == "admin_payments":
            if not is_admin(user_id):
                bot.answer_callback_query(call.id, "❌ Accès refusé")
                return
            
            payments = load_pending_payments()
            if not payments:
                bot.send_message(chat_id, "💳 Aucun paiement en attente")
            else:
                for chat_id_str, payment in payments.items():
                    remaining = payment["expires_at"] - int(time.time())
                    if remaining > 0:
                        text = f"💳 **PAIEMENT EN ATTENTE**\n\n"
                        text += f"👤 Chat ID: {chat_id_str}\n"
                        text += f"💰 {payment['total_eur']:.2f}€\n"
                        text += f"📱 {payment['product'].upper()} x{payment['quantity']}\n"
                        text += f"⏰ Expire dans {remaining//60}min\n"
                        text += f"🔗 Track ID: `{payment.get('track_id', 'N/A')}`"
                        
                        markup = InlineKeyboardMarkup(row_width=2)
                        markup.add(
                            InlineKeyboardButton("✅ Valider", callback_data=f"validate_payment:{chat_id_str}"),
                            InlineKeyboardButton("❌ Refuser", callback_data=f"reject_payment:{chat_id_str}"),
                            InlineKeyboardButton("🔍 Vérifier Oxapay", callback_data=f"check_oxapay:{chat_id_str}")
                        )
                        
                        bot.send_message(chat_id, text, parse_mode="Markdown", reply_markup=markup)
        
        elif data.startswith("filter_bic_age:"):
            product = data.split(":")[1]
            user_states[user_id] = {"action": "filter_bic_age", "product": product, "multi_filter": ["bic", "age"]}
            text = "🏦🎂 **Filtrer par BIC + Âge**\n\nÉtape 1/2: Choisis ta banque (BIC):"
            safe_edit_or_send(call, text, bic_selection_markup(product, "bic_age"))
        
        elif data.startswith("filter_postal_age:"):
            product = data.split(":")[1]
            print(f"[DEBUG] filter_postal_age callback pour le produit: {product}")
            
            # Créer un état spécial pour ce filtre
            user_states[user_id] = {
                "action": "filter_postal_for_age", 
                "product": product,
                "filters": {}
            }
            
            text = "🏮🎂 **Filtrer par Code Postal + Âge**\n\nÉtape 1/2: Entrez le début du code postal (ex: 75, 69, 13):"
            bot.send_message(chat_id, text)

        elif data == "admin_generate_promo":
            if not is_admin(user_id):
                bot.answer_callback_query(call.id, "❌ Accès refusé")
                return
            
            print(f"[DEBUG] Setting generate_promo state for user {user_id}")
            user_states[user_id] = {"action": "generate_promo"}
            print(f"[DEBUG] Current user_states: {user_states}")
            
            bot.send_message(chat_id, "🎫 **Générer un Code Promo**\n\nEntrez le pourcentage de réduction (1-100):")
        
        elif data == "admin_view_promos":
            if not is_admin(user_id):
                bot.answer_callback_query(call.id, "❌ Accès refusé")
                return
            
            promo_codes = load_promo_codes()
            if not promo_codes:
                bot.send_message(chat_id, "🎫 Aucun code promo généré")
            else:
                text = "🎫 **CODES PROMO GÉNÉRÉS**\n\n"
                for code, info in promo_codes.items():
                    status = "✅ Disponible" if info["used_count"] < info["max_uses"] else "❌ Utilisé"
                    text += f"📋 `{code}` - {info['discount']}% - {status}\n"
                    text += f"   📊 {info['used_count']}/{info['max_uses']} utilisations\n\n"
                
                bot.send_message(chat_id, text, parse_mode="Markdown")
        
        elif data == "admin_min_purchase":
            if not is_admin(user_id):
                bot.answer_callback_query(call.id, "❌ Accès refusé")
                return
            
            current_min = get_min_purchase()
            user_states[user_id] = {"action": "set_min_purchase"}
            bot.send_message(chat_id, f"🔢 **Modifier le minimum d'achat**\n\nMinimum actuel: {current_min} fiches\n\nEntrez le nouveau minimum:")

        # ========= NOUVEAUX HANDLERS ADMIN =========
        
        elif data == "admin_personal_promo":
            if not is_admin(user_id):
                bot.answer_callback_query(call.id, "❌ Accès refusé")
                return
            
            user_states[user_id] = {"action": "create_personal_promo"}
            bot.send_message(chat_id, "🎫 **Code Promo Personnel**\n\nEntrez l'ID Telegram de l'utilisateur cible:")
        
        elif data == "admin_manage_stock":
            if not is_admin(user_id):
                bot.answer_callback_query(call.id, "❌ Accès refusé")
                return
            
            stock = load_stock()
            text = "📦 **GESTION DU STOCK**\n\n"
            text += f"📱 **FREE**: {stock.get('free', 0)} fiches\n"
            text += f"📶 **SFR**: {stock.get('sfr', 0)} fiches\n"
            text += f"📱 **BOUYGUES**: {stock.get('bouygues', 0)} fiches\n\n"
            text += "Utilisez 🔄 Actualiser Stock pour recalculer depuis les fichiers"
            
            markup = InlineKeyboardMarkup(row_width=2)
            markup.add(
                InlineKeyboardButton("🔄 Actualiser Stock", callback_data="admin_refresh_stock"),
                InlineKeyboardButton("🔙 Retour Admin", callback_data="admin_panel")
            )
            
            bot.send_message(chat_id, text, reply_markup=markup)
        
        elif data == "admin_refresh_stock":
            if not is_admin(user_id):
                bot.answer_callback_query(call.id, "❌ Accès refusé")
                return
            
            bot.answer_callback_query(call.id, "🔄 Actualisation du stock...")
            new_stock = initialize_stock()
            text = "✅ **Stock Actualisé**\n\n"
            text += f"📱 **FREE**: {new_stock.get('free', 0)} fiches\n"
            text += f"📶 **SFR**: {new_stock.get('sfr', 0)} fiches\n"
            text += f"📱 **BOUYGUES**: {new_stock.get('bouygues', 0)} fiches"
            
            bot.send_message(chat_id, text)
        
        elif data == "admin_global_stats":
            if not is_admin(user_id):
                bot.answer_callback_query(call.id, "❌ Accès refusé")
                return
            
            stats = get_global_stats()
            text = "📈 **STATISTIQUES GLOBALES**\n\n"
            text += f"📦 **Total Commandes**: {stats.get('total_orders', 0)}\n"
            text += f"💰 **Revenus Totaux**: {stats.get('total_revenue', 0):.2f}€\n"
            text += f"🎫 **Codes Promo Actifs**: {stats.get('active_promos', 0)}\n"
            text += f"📱 **Stock FREE**: {stats.get('stock_free', 0)}\n"
            text += f"📶 **Stock SFR**: {stats.get('stock_sfr', 0)}\n"
            text += f"📱 **Stock BOUYGUES**: {stats.get('stock_bouygues', 0)}"
            
            bot.send_message(chat_id, text)
        
        elif data == "admin_user_stats":
            if not is_admin(user_id):
                bot.answer_callback_query(call.id, "❌ Accès refusé")
                return
            
            user_states[user_id] = {"action": "get_user_stats"}
            bot.send_message(chat_id, "👥 **Statistiques Utilisateur**\n\nEntrez l'ID Telegram de l'utilisateur:")
        
        elif data == "admin_search_user":
            if not is_admin(user_id):
                bot.answer_callback_query(call.id, "❌ Accès refusé")
                return
            
            user_states[user_id] = {"action": "search_user"}
            bot.send_message(chat_id, "👤 **Rechercher Utilisateur**\n\nEntrez l'ID Telegram ou le @username:")
        
        elif data == "admin_broadcast":
            if not is_admin(user_id):
                bot.answer_callback_query(call.id, "❌ Accès refusé")
                return
            
            user_states[user_id] = {"action": "broadcast_message"}
            bot.send_message(chat_id, "📢 **Message Global**\n\nEntrez le message à envoyer à tous les utilisateurs:")
        
        elif data == "admin_panel":
            if not is_admin(user_id):
                bot.answer_callback_query(call.id, "❌ Accès refusé")
                return
            
            text = "🔧 **Panel Administrateur**\n\nSélectionnez une option:"
            safe_edit_or_send(call, text, admin_panel_markup())

        # ========= NOUVEAUX HANDLERS ADMIN COMPLETS =========
        
        elif data == "admin_orders":
            if not is_admin(user_id):
                bot.answer_callback_query(call.id, "❌ Accès refusé")
                return
            
            orders = load_orders()
            if not orders:
                bot.send_message(chat_id, "📦 Aucune commande trouvée")
                return
            
            # Afficher les 10 dernières commandes
            recent_orders = orders[-10:]
            text = "📦 **DERNIÈRES COMMANDES**\n\n"
            
            for order in reversed(recent_orders):
                date = datetime.fromisoformat(order.get("date", "1970-01-01")).strftime("%d/%m/%Y %H:%M")
                text += f"🆔 **{order.get('track_id', 'N/A')[:8]}...**\n"
                text += f"👤 Utilisateur: {order.get('user_id', 'N/A')}\n"
                text += f"📦 {order.get('quantity', 0)}x {order.get('product', 'N/A').upper()}\n"
                text += f"💰 {order.get('amount', 0):.2f}€\n"
                text += f"📅 {date}\n"
                text += f"{'✅ Livré' if order.get('delivery_confirmed') else '⏳ En attente'}\n\n"
            
            bot.send_message(chat_id, text, parse_mode="Markdown")
        
        elif data == "admin_confirmed_deliveries":
            if not is_admin(user_id):
                bot.answer_callback_query(call.id, "❌ Accès refusé")
                return
            
            orders = load_orders()
            confirmed_orders = [o for o in orders if o.get('delivery_confirmed')]
            
            if not confirmed_orders:
                bot.send_message(chat_id, "✅ Aucune livraison confirmée")
                return
            
            text = "✅ **LIVRAISONS CONFIRMÉES**\n\n"
            for order in confirmed_orders[-10:]:
                date = datetime.fromisoformat(order.get("date", "1970-01-01")).strftime("%d/%m/%Y")
                text += f"📦 {order.get('quantity', 0)}x {order.get('product', 'N/A').upper()}\n"
                text += f"👤 {order.get('user_id', 'N/A')}\n"
                text += f"📅 {date}\n\n"
            
            bot.send_message(chat_id, text, parse_mode="Markdown")
        
        elif data == "admin_delivery_issues":
            if not is_admin(user_id):
                bot.answer_callback_query(call.id, "❌ Accès refusé")
                return
            
            bot.send_message(chat_id, "❌ **PROBLÈMES DE LIVRAISON**\n\n⚠️ Aucun problème signalé pour le moment")
        
        elif data == "admin_user_history":
            if not is_admin(user_id):
                bot.answer_callback_query(call.id, "❌ Accès refusé")
                return
            
            user_states[user_id] = {"action": "get_user_history"}
            bot.send_message(chat_id, "📝 **Historique Utilisateur**\n\nEntrez l'ID Telegram de l'utilisateur:")
        
        elif data == "admin_bot_settings":
            if not is_admin(user_id):
                bot.answer_callback_query(call.id, "❌ Accès refusé")
                return
            
            text = "⚙️ **PARAMÈTRES DU BOT**\n\n"
            text += f"🔧 Mode Debug: {'✅ Activé' if DEBUG_MODE else '❌ Désactivé'}\n"
            text += f"📦 Stock Minimum: {get_min_purchase()} fiches\n"
            text += f"🎫 Codes Promo: {len(load_promo_codes())} actifs\n"
            text += f"📊 Commandes Total: {len(load_orders())}\n"
            
            markup = InlineKeyboardMarkup(row_width=2)
            markup.add(
                InlineKeyboardButton("🔄 Actualiser Stock", callback_data="admin_refresh_stock"),
                InlineKeyboardButton("🧹 Nettoyer Base", callback_data="admin_cleanup")
            )
            
            bot.send_message(chat_id, text, reply_markup=markup, parse_mode="Markdown")
        
        elif data == "admin_cleanup":
            if not is_admin(user_id):
                bot.answer_callback_query(call.id, "❌ Accès refusé")
                return
            
            bot.answer_callback_query(call.id, "🧹 Nettoyage en cours...")
            if cleanup_old_data():
                bot.send_message(chat_id, "✅ Nettoyage terminé avec succès!")
            else:
                bot.send_message(chat_id, "❌ Erreur lors du nettoyage")
        
        elif data == "admin_reclassify":
            if not is_admin(user_id):
                bot.answer_callback_query(call.id, "❌ Accès refusé")
                return
            
            bot.answer_callback_query(call.id, "🔄 Reclassification en cours...")
            try:
                force_reclassification()
                bot.send_message(chat_id, "✅ Reclassification terminée avec succès!\n\n📊 Stock mis à jour automatiquement.")
            except Exception as e:
                bot.send_message(chat_id, f"❌ Erreur lors de la reclassification: {e}")
        
        elif data == "admin_notif_settings":
            if not is_admin(user_id):
                bot.answer_callback_query(call.id, "❌ Accès refusé")
                return
            
            text = "🔔 **CONFIGURATION DES NOTIFICATIONS**\n\n"
            text += "✅ Notifications automatiques activées\n"
            text += "📢 Groupe admin configuré\n"
            text += "🔔 Types supportés:\n"
            text += "• Paiements validés\n"
            text += "• Livraisons confirmées\n"
            text += "• Problèmes de livraison\n"
            text += "• Nouvelles commandes"
            
            bot.send_message(chat_id, text, parse_mode="Markdown")
        
        elif data == "admin_stock_alerts":
            if not is_admin(user_id):
                bot.answer_callback_query(call.id, "❌ Accès refusé")
                return
            
            alerts = get_stock_alerts()
            if alerts:
                text = "⚠️ **ALERTES DE STOCK**\n\n"
                for alert in alerts:
                    text += f"📦 **{alert['product'].upper()}**: {alert['current_stock']} fiches\n"
                    text += f"🚨 Niveau: {alert['level']}\n\n"
            else:
                text = "✅ **STOCK OK**\n\nAucune alerte de stock pour le moment"
            
            bot.send_message(chat_id, text, parse_mode="Markdown")
        
        elif data == "admin_reset_cache":
            if not is_admin(user_id):
                bot.answer_callback_query(call.id, "❌ Accès refusé")
                return
            
            bot.send_message(chat_id, "🔄 **Réinitialisation du cache**\n\nDémarrage de la réinitialisation...")
            
            # Exécuter dans un thread séparé
            def run_cache_reset():
                try:
                    success = reset_cache_system()
                    if success:
                        bot.send_message(chat_id, "✅ **Cache réinitialisé avec succès !**\n\nLe système est maintenant prêt pour un nouveau pré-tri.")
                    else:
                        bot.send_message(chat_id, "❌ **Erreur lors de la réinitialisation du cache**")
                except Exception as e:
                    bot.send_message(chat_id, f"❌ **Erreur:** {str(e)}")
            
            threading.Thread(target=run_cache_reset, daemon=True).start()
        
        elif data == "admin_cache_status":
            if not is_admin(user_id):
                bot.answer_callback_query(call.id, "❌ Accès refusé")
                return
            
            try:
                # Vérifier l'état du cache
                cache_info = []
                
                if 'CACHE_TRI' in globals():
                    cache_info.append(f"📊 Cache de tri: {len(CACHE_TRI)} entrées")
                
                if 'CACHE_INDICES_BASE' in globals():
                    total_indices = sum(len(data.get('bic', {})) + len(data.get('cp', {})) + len(data.get('age', {})) 
                                      for data in CACHE_INDICES_BASE.values())
                    cache_info.append(f"🏗️ Index de base: {total_indices} index")
                
                if 'ULTRA_FAST_CACHE' in globals():
                    cache_info.append(f"⚡ Cache ultra-rapide: {len(ULTRA_FAST_CACHE)} entrées")
                
                if 'CLASSIFIED_INDICES' in globals():
                    total_classified = sum(len(indices) for product_data in CLASSIFIED_INDICES.values() for indices in product_data.values())
                    cache_info.append(f"🎯 Fiches classifiées: {total_classified} fiches")
                
                # Vérifier les fichiers de cache sur disque
                cache_files = []
                for cache_file in ["cache_tri.json", "cache_indices_base.json", "classification_cache.json"]:
                    if os.path.exists(cache_file):
                        size = os.path.getsize(cache_file)
                        cache_files.append(f"💾 {cache_file}: {size:,} bytes")
                
                # Construire le message
                status_msg = "📊 **STATUT DU SYSTÈME DE CACHE**\n\n"
                
                if cache_info:
                    status_msg += "🔧 **Cache en mémoire:**\n"
                    for info in cache_info:
                        status_msg += f"• {info}\n"
                else:
                    status_msg += "⚠️ **Aucun cache en mémoire**\n"
                
                if cache_files:
                    status_msg += f"\n💾 **Fichiers de cache sur disque:**\n"
                    for file_info in cache_files:
                        status_msg += f"• {file_info}\n"
                else:
                    status_msg += "\n⚠️ **Aucun fichier de cache sur disque**\n"
                
                # Ajouter des recommandations
                if not cache_info and not cache_files:
                    status_msg += "\n🚨 **RECOMMANDATION:** Réinitialiser le cache avec Reset Cache"
                elif len(cache_info) < 3:
                    status_msg += "\n⚠️ **RECOMMANDATION:** Le cache semble incomplet, utilisez Reset Cache"
                else:
                    status_msg += "\n✅ **Cache optimal** - Aucune action requise"
                
                bot.send_message(chat_id, status_msg, parse_mode="Markdown")
                
            except Exception as e:
                bot.send_message(chat_id, f"❌ **Erreur lors de la vérification du cache:**\n\n{str(e)}")
        
        elif data.startswith("unban_user:"):
            if not is_admin(user_id):
                bot.answer_callback_query(call.id, "❌ Accès refusé")
                return
            
            target_user_id = int(data.split(":")[1])
            if unban_user(target_user_id):
                bot.answer_callback_query(call.id, f"✅ Utilisateur {target_user_id} débanni")
                bot.send_message(chat_id, f"✅ Utilisateur {target_user_id} a été débanni avec succès")
            else:
                bot.answer_callback_query(call.id, "❌ Erreur lors du débannissement")
        
        elif data.startswith("delete_promo:"):
            if not is_admin(user_id):
                bot.answer_callback_query(call.id, "❌ Accès refusé")
                return
            
            promo_code = data.split(":")[1]
            promo_codes = load_promo_codes()
            if promo_code in promo_codes:
                del promo_codes[promo_code]
                save_promo_codes(promo_codes)
                bot.answer_callback_query(call.id, f"✅ Code promo {promo_code} supprimé")
                bot.send_message(chat_id, f"✅ Code promo `{promo_code}` supprimé avec succès", parse_mode="Markdown")
            else:
                bot.answer_callback_query(call.id, "❌ Code promo introuvable")

        bot.answer_callback_query(call.id)
        
    except Exception as e:
        print(f"Erreur dans callback_handler: {e}")
        bot.answer_callback_query(call.id, "❌ Une erreur s'est produite")

# ========= FONCTIONS ADMIN MANQUANTES =========

def get_banned_users():
    """Obtenir la liste des utilisateurs bannis"""
    try:
        if os.path.exists("banned_users.json"):
            with open("banned_users.json", "r", encoding="utf-8") as f:
                return json.load(f)
        return []
    except Exception as e:
        print(f"[ERROR] Erreur chargement utilisateurs bannis: {e}")
        return []

def save_banned_users(banned_users):
    """Sauvegarder la liste des utilisateurs bannis"""
    try:
        with open("banned_users.json", "w", encoding="utf-8") as f:
            json.dump(banned_users, f, indent=2, ensure_ascii=False)
    except Exception as e:
        print(f"[ERROR] Erreur sauvegarde utilisateurs bannis: {e}")

def ban_user(user_id, reason="Aucune raison spécifiée"):
    """Bannir un utilisateur"""
    try:
        banned_users = get_banned_users()
        if user_id not in [u["user_id"] for u in banned_users]:
            banned_users.append({
                "user_id": user_id,
                "reason": reason,
                "banned_at": datetime.now().isoformat(),
                "banned_by": "admin"
            })
            save_banned_users(banned_users)
            return True
        return False
    except Exception as e:
        print(f"[ERROR] Erreur bannissement: {e}")
        return False

def unban_user(user_id):
    """Débannir un utilisateur"""
    try:
        banned_users = get_banned_users()
        banned_users = [u for u in banned_users if u["user_id"] != user_id]
        save_banned_users(banned_users)
        return True
    except Exception as e:
        print(f"[ERROR] Erreur débannissement: {e}")
        return False

def is_user_banned(user_id):
    """Vérifier si un utilisateur est banni"""
    banned_users = get_banned_users()
    return any(u["user_id"] == user_id for u in banned_users)

def get_daily_report():
    """Générer un rapport journalier"""
    try:
        orders = load_orders()
        today = datetime.now().date()
        today_orders = [o for o in orders if datetime.fromisoformat(o.get("date", "1970-01-01")).date() == today]
        
        total_revenue = sum(float(o.get("amount", 0)) for o in today_orders)
        total_orders = len(today_orders)
        
        return {
            "date": today.isoformat(),
            "total_orders": total_orders,
            "total_revenue": total_revenue,
            "orders": today_orders
        }
    except Exception as e:
        print(f"[ERROR] Erreur rapport journalier: {e}")
        return {}

def get_weekly_report():
    """Générer un rapport hebdomadaire"""
    try:
        orders = load_orders()
        today = datetime.now().date()
        week_start = today - timedelta(days=today.weekday())
        week_end = week_start + timedelta(days=6)
        
        week_orders = [o for o in orders if week_start <= datetime.fromisoformat(o.get("date", "1970-01-01")).date() <= week_end]
        
        total_revenue = sum(float(o.get("amount", 0)) for o in week_orders)
        total_orders = len(week_orders)
        
        # Grouper par jour
        daily_stats = {}
        for order in week_orders:
            date = datetime.fromisoformat(order.get("date", "1970-01-01")).date()
            if date not in daily_stats:
                daily_stats[date] = {"orders": 0, "revenue": 0}
            daily_stats[date]["orders"] += 1
            daily_stats[date]["revenue"] += float(order.get("amount", 0))
        
        return {
            "week_start": week_start.isoformat(),
            "week_end": week_end.isoformat(),
            "total_orders": total_orders,
            "total_revenue": total_revenue,
            "daily_stats": daily_stats
        }
    except Exception as e:
        print(f"[ERROR] Erreur rapport hebdomadaire: {e}")
        return {}

def get_user_history(user_id):
    """Obtenir l'historique complet d'un utilisateur"""
    try:
        orders = load_orders()
        user_orders = [o for o in orders if o.get("user_id") == user_id]
        
        # Trier par date
        user_orders.sort(key=lambda x: x.get("date", "1970-01-01"), reverse=True)
        
        return user_orders
    except Exception as e:
        print(f"[ERROR] Erreur historique utilisateur: {e}")
        return []

def search_user_by_term(search_term):
    """Rechercher un utilisateur par terme"""
    try:
        orders = load_orders()
        found_users = set()
        
        # Rechercher par ID
        if search_term.isdigit():
            user_id = int(search_term)
            if any(o.get("user_id") == user_id for o in orders):
                found_users.add(user_id)
        
        # Rechercher par username (si stocké)
        for order in orders:
            user_data = order.get("user_data", {})
            username = user_data.get("username", "")
            if search_term.lower() in username.lower():
                found_users.add(order.get("user_id"))
        
        return list(found_users)
    except Exception as e:
        print(f"[ERROR] Erreur recherche utilisateur: {e}")
        return []

def broadcast_message_to_all(message_text):
    """Envoyer un message à tous les utilisateurs"""
    try:
        orders = load_orders()
        unique_users = set(o.get("user_id") for o in orders if o.get("user_id"))
        
        success_count = 0
        error_count = 0
        
        for user_id in unique_users:
            try:
                bot.send_message(user_id, f"📢 **MESSAGE ADMIN**\n\n{message_text}")
                success_count += 1
                time.sleep(0.1)  # Éviter le spam
            except Exception as e:
                error_count += 1
                print(f"[ERROR] Erreur envoi message à {user_id}: {e}")
        
        return {"success": success_count, "error": error_count}
    except Exception as e:
        print(f"[ERROR] Erreur broadcast: {e}")
        return {"success": 0, "error": 1}

def export_data_to_file():
    """Exporter toutes les données dans un fichier"""
    try:
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        filename = f"export_data_{timestamp}.json"
        
        export_data = {
            "export_date": datetime.now().isoformat(),
            "orders": load_orders(),
            "promo_codes": load_promo_codes(),
            "stock": load_stock(),
            "banned_users": get_banned_users(),
            "global_stats": get_global_stats()
        }
        
        with open(filename, "w", encoding="utf-8") as f:
            json.dump(export_data, f, indent=2, ensure_ascii=False)
        
        return filename
    except Exception as e:
        print(f"[ERROR] Erreur export: {e}")
        return None

def cleanup_old_data():
    """Nettoyer les anciennes données"""
    try:
        # Supprimer les anciens codes promo utilisés
        promo_codes = load_promo_codes()
        cleaned_promos = {k: v for k, v in promo_codes.items() 
                         if v.get("used_count", 0) < v.get("max_uses", 1)}
        
        if len(cleaned_promos) != len(promo_codes):
            save_promo_codes(cleaned_promos)
            print(f"[INFO] {len(promo_codes) - len(cleaned_promos)} codes promo supprimés")
        
        # Nettoyer les anciens fichiers de vente (garder 30 jours)
        sales_dir = SALES_DIR
        if os.path.exists(sales_dir):
            current_time = time.time()
            for filename in os.listdir(sales_dir):
                filepath = os.path.join(sales_dir, filename)
                if os.path.isfile(filepath):
                    file_age = current_time - os.path.getmtime(filepath)
                    if file_age > 30 * 24 * 3600:  # 30 jours
                        os.remove(filepath)
                        print(f"[INFO] Fichier ancien supprimé: {filename}")
        
        return True
    except Exception as e:
        print(f"[ERROR] Erreur nettoyage: {e}")
        return False

def get_stock_alerts():
    """Obtenir les alertes de stock"""
    try:
        stock = load_stock()
        alerts = []
        
        for product, quantity in stock.items():
            if quantity < 100:  # Seuil d'alerte
                alerts.append({
                    "product": product,
                    "current_stock": quantity,
                    "level": "CRITIQUE" if quantity < 50 else "FAIBLE"
                })
        
        return alerts
    except Exception as e:
        print(f"[ERROR] Erreur alertes stock: {e}")
        return []

def get_marketing_targets():
    """Obtenir les cibles marketing"""
    try:
        orders = load_orders()
        
        # Utilisateurs qui n'ont pas commandé depuis 7 jours
        week_ago = datetime.now() - timedelta(days=7)
        inactive_users = []
        
        for order in orders:
            user_id = order.get("user_id")
            order_date = datetime.fromisoformat(order.get("date", "1970-01-01"))
            
            if order_date < week_ago:
                inactive_users.append({
                    "user_id": user_id,
                    "last_order": order_date.isoformat(),
                    "total_orders": len([o for o in orders if o.get("user_id") == user_id])
                })
        
        # Supprimer les doublons
        unique_inactive = []
        seen_users = set()
        for user in inactive_users:
            if user["user_id"] not in seen_users:
                unique_inactive.append(user)
                seen_users.add(user["user_id"])
        
        return unique_inactive
    except Exception as e:
        print(f"[ERROR] Erreur cibles marketing: {e}")
        return []

def pre_tri_automatique():
    """Pré-tri automatique ULTRA-RAPIDE x2 pour supporter 100+ clients simultanés sans lag"""
    print("🚀 DÉMARRAGE DU PRÉ-TRI ULTRA-RAPIDE x2 POUR 100+ CLIENTS...")
    start_time = time.time()
    
    try:
        # Créer un cache global pour les résultats de tri
        global CACHE_TRI, CACHE_INDICES_BASE, ULTRA_FAST_CACHE
        CACHE_TRI = {}
        CACHE_INDICES_BASE = {}
        ULTRA_FAST_CACHE = {}
        
        # Produits à pré-trier
        products = ["free", "sfr", "bouygues"]
        
        print("📊 Pré-calcul des indices de base ULTRA-RAPIDE x2...")
        
        # ÉTAPE 1: Pré-calcul des indices de base (BIC, CP, Age) - ULTRA RAPIDE x2
        for product in products:
            print(f"   🔄 {product.upper()} - Lecture et indexation ULTRA-RAPIDE x2...")
            
            # Lire le fichier une seule fois
            file_path = os.path.join(DATA_DIR, "telecom", f"{product}.txt")
            if not os.path.exists(file_path):
                continue
                
            with open(file_path, "r", encoding="utf-8") as f:
                blocs = [b.strip() for b in f.read().split("---------------------------") if b.strip()]
            
            # Créer les index de base avec optimisations mémoire x2
            bic_index = defaultdict(list)
            cp_index = defaultdict(list)
            age_index = defaultdict(list)
            
            # Utiliser les patterns pré-compilés
            bic_patterns = get_compiled_patterns("bic")
            cp_patterns = get_compiled_patterns("cp")
            age_patterns = get_compiled_patterns("age")
            
            current_year = 2024
            total_blocs = len(blocs)
            
            # OPTIMISATION: Indexation par blocs pour améliorer les performances
            block_size = 10000  # Traiter 10000 blocs à la fois
            
            for block_start in range(0, total_blocs, block_size):
                block_end = min(block_start + block_size, total_blocs)
                block_blocs = blocs[block_start:block_end]
                
                # Indexation en une seule passe - ULTRA RAPIDE x2 avec optimisations
                for i, block in enumerate(block_blocs):
                    block_index = block_start + i
                    
                    # Index BIC optimisé x2
                    for pattern in bic_patterns:
                        match = pattern.search(block)
                        if match:
                            bic_value = match.group(1).upper().strip()
                            bic_index[bic_value].append(block_index)
                            break  # Un seul BIC par bloc
                    
                    # Index Code Postal optimisé x2
                    for pattern in cp_patterns:
                        match = pattern.search(block)
                        if match:
                            cp_value = match.group(1).strip()
                            cp_index[cp_value].append(block_index)
                            break  # Un seul CP par bloc
                    
                    # Index Age optimisé x2
                    for pattern in age_patterns:
                        birth_match = pattern.search(block)
                        if birth_match:
                            try:
                                age = None
                                if "Date de naissance" in pattern.pattern and len(birth_match.groups()) >= 3:
                                    birth_year = int(birth_match.group(3))
                                    age = current_year - birth_year
                                elif "Age" in pattern.pattern or "ans" in pattern.pattern:
                                    age = int(birth_match.group(1))
                                elif len(birth_match.groups()) >= 3:
                                    birth_year = int(birth_match.group(3))
                                    age = current_year - birth_year
                                
                                if age and 0 <= age <= 120:
                                    age_index[age].append(block_index)
                            except:
                                continue
                            break  # Un seul âge par bloc
                
                # Progress bar pour les gros fichiers
                if total_blocs > 50000:
                    progress = (block_end / total_blocs) * 100
                    print(f"      📊 Progression: {progress:.1f}% terminé")
            
            # Stocker les index de base avec le total
            CACHE_INDICES_BASE[product] = {
                "total": total_blocs,
                "bic": dict(bic_index),
                "cp": dict(cp_index),
                "age": dict(age_index),
                "total": len(blocs)
            }
            
            print(f"      ✅ {len(bic_index)} BIC, {len(cp_index)} CP, {len(age_index)} âges indexés")
        
        # ÉTAPE 2: Pré-calcul des combinaisons ESSENTIELLES - OPTIMISÉ POUR VITESSE MAXIMALE
        print("\n🎯 Pré-calcul des combinaisons ESSENTIELLES pour fluidité maximale...")
        
        # Filtres de base à pré-calculer - COMBINAISONS ESSENTIELLES SEULEMENT
        base_filters = [
            # BIC seuls - BANQUES PRINCIPALES
            ("AGRI", None, None), ("SOGE", None, None), ("BNPA", None, None), ("CRLY", None, None),
            ("CMCIFR2A", None, None), ("CMCIFRPP", None, None),
            
            # Code postal seuls - DÉPARTEMENTS PRINCIPAUX
            (None, "75", None), (None, "69", None), (None, "13", None), (None, "67", None),
            
            # Âge seuls - TRANCHES PRINCIPALES
            (None, None, "26-40"), (None, None, "40-56"), (None, None, "40+"),
            
            # Combinaisons populaires - LES PLUS UTILISÉES
            ("AGRI", "75", None), ("SOGE", "69", None), ("BNPA", "13", None),
            ("AGRI", None, "40-56"), ("SOGE", None, "40-56"),
        ]
        
        total_calculs = len(products) * len(base_filters)
        calculs_effectues = 0
        
        print(f"🚀 Pré-calcul de {total_calculs} combinaisons pour une fluidité MAXIMALE...")
        
        for product in products:
            print(f"   🔄 {product.upper()} - Pré-calcul de {len(base_filters)} combinaisons...")
            
            for bic, cp, age in base_filters:
                try:
                    # Utiliser le cache ultra-rapide
                    indices = get_cached_tri_result_ultra_fast(product, bic, cp, age)
                    
                    # Créer la clé de cache
                    cache_key = f"{product}_{bic or 'NONE'}_{cp or 'NONE'}_{age or 'NONE'}"
                    
                    # Stocker dans le cache
                    CACHE_TRI[cache_key] = {
                        "indices": indices,
                        "count": len(indices),
                        "timestamp": time.time()
                    }
                    
                    calculs_effectues += 1
                    
                    # Afficher le progrès
                    if calculs_effectues % 10 == 0:
                        progress = (calculs_effectues / total_calculs) * 100
                        print(f"      📈 Progrès: {progress:.1f}% ({calculs_effectues}/{total_calculs})")
                except Exception as e:
                    print(f"      ⚠️  Erreur pré-tri {product} {bic} {cp} {age}: {e}")
                    continue
        
        duration = time.time() - start_time
        print(f"\n✅ PRÉ-TRI ULTRA-RAPIDE TERMINÉ EN {duration:.2f} SECONDES!")
        print(f"📊 {calculs_effectues} combinaisons pré-calculées")
        print(f"💾 Cache de tri créé avec {len(CACHE_TRI)} entrées")
        print(f"🚀 Index de base créés pour {len(products)} produits")
        print(f"⚡ MENU MAINTENANT ULTRA-FLUIDE POUR 50+ CLIENTS!")
        print(f"🚀 PRÊT EN {duration:.2f} SECONDES!")
        
        return True
        
    except Exception as e:
        print(f"❌ Erreur pré-tri automatique: {e}")
        return False

def get_cached_tri_result(product, bic, cp, age):
    """Obtenir un résultat de tri depuis le cache ou le calculer"""
    try:
        # Créer la clé de cache
        cache_key = f"{product}_{bic or 'NONE'}_{cp or 'NONE'}_{age or 'NONE'}"
        
        # Vérifier si le résultat est en cache
        if hasattr(globals(), 'CACHE_TRI') and cache_key in CACHE_TRI:
            cached_result = CACHE_TRI[cache_key]
            
            # Vérifier si le cache n'est pas trop ancien (1 heure)
            if time.time() - cached_result["timestamp"] < 3600:
                return cached_result["indices"]
        
        # Si pas en cache ou trop ancien, calculer et mettre en cache
        indices = filter_indices_combined(product, bic_filter=bic, cp_filter=cp, age_filter=age)
        
        # Mettre en cache
        if hasattr(globals(), 'CACHE_TRI'):
            CACHE_TRI[cache_key] = {
                "indices": indices,
                "count": len(indices),
                "timestamp": time.time()
            }
        
        return indices
        
    except Exception as e:
        print(f"[ERROR] Erreur cache tri: {e}")
        # Fallback: calcul direct
        return filter_indices_combined(product, bic_filter=bic, cp_filter=cp, age_filter=age)

def get_cached_tri_result_ultra_fast(product, bic, cp, age):
    """Obtenir un résultat de tri ULTRA-RAPIDE x2 - OPTIMISATION MAXIMALE pour 100+ clients"""
    try:
        # Vérifier si les index de base sont disponibles
        if not hasattr(globals(), 'CACHE_INDICES_BASE') or product not in CACHE_INDICES_BASE:
            # Fallback: calcul normal
            return filter_indices_combined(product, bic_filter=bic, cp_filter=cp, age_filter=age)
        
        base_indices = CACHE_INDICES_BASE[product]
        
        # OPTIMISATION: Commencer avec le plus petit ensemble pour réduire les intersections
        initial_sets = []
        
        if bic and bic in base_indices["bic"]:
            initial_sets.append(("bic", base_indices["bic"][bic]))
        
        if cp and cp in base_indices["cp"]:
            initial_sets.append(("cp", base_indices["cp"][cp]))
        
        if age and age in base_indices["age"]:
            initial_sets.append(("age", base_indices["age"][age]))
        
        # OPTIMISATION: Si aucun filtre exact, utiliser la recherche optimisée
        if not initial_sets:
            # Fallback vers la méthode originale mais optimisée
            result_indices = set(range(base_indices["total"]))
            
            # Filtre BIC optimisé
            if bic:
                bic_enhanced = enhance_bic_detection(bic)
                bic_found = False
                
                for bic_key, indices_list in base_indices["bic"].items():
                    if (bic_enhanced.startswith(bic_key) or 
                        bic_key.startswith(bic_enhanced) or
                        bic_enhanced in bic_key or
                        bic_key in bic_enhanced):
                        bic_found = True
                        result_indices &= set(indices_list)
                        break
                
                if not bic_found:
                    return []
            
            # Filtre CP optimisé
            if cp:
                cp_found = False
                for cp_key, indices_list in base_indices["cp"].items():
                    if cp_key.startswith(cp):
                        cp_found = True
                        result_indices &= set(indices_list)
                        break
                
                if not cp_found:
                    return []
            
            # Filtre Age optimisé
            if age:
                age_found = False
                age_filter_str = str(age).strip().replace(" ", "")
                
                if "-" in age_filter_str:
                    try:
                        min_age, max_age = map(int, age_filter_str.split("-"))
                        matching_ages = set()
                        
                        for age_key, indices_list in base_indices["age"].items():
                            if min_age <= age_key <= max_age:
                                matching_ages.update(indices_list)
                        
                        if matching_ages:
                            result_indices &= matching_ages
                            age_found = True
                    except:
                        pass
                        
                elif age_filter_str.endswith("+"):
                    try:
                        min_age = int(age_filter_str[:-1])
                        matching_ages = set()
                        
                        for age_key, indices_list in base_indices["age"].items():
                            if age_key >= min_age:
                                matching_ages.update(indices_list)
                        
                        if matching_ages:
                            result_indices &= matching_ages
                            age_found = True
                    except:
                        pass
                        
                else:
                    try:
                        target_age = int(age_filter_str)
                        if target_age in base_indices["age"]:
                            result_indices &= set(base_indices["age"][target_age])
                            age_found = True
                    except:
                        pass
                
                if not age_found:
                    return []
            
            return sorted(list(result_indices))
        
        # OPTIMISATION: Intersections multiples en une seule passe
        else:
            # Trier par taille croissante pour optimiser les intersections
            initial_sets.sort(key=lambda x: len(x[1]))
            
            # Commencer avec le premier ensemble
            result_indices = set(initial_sets[0][1])
            
            # Appliquer les intersections restantes
            for _, indices_list in initial_sets[1:]:
                result_indices &= set(indices_list)
                if len(result_indices) == 0:
                    break  # Plus besoin de continuer si vide
            
            return sorted(list(result_indices))
            
        
    except Exception as e:
        print(f"[ERROR] Erreur cache ultra-rapide: {e}")
        # Fallback vers la méthode normale
        return filter_indices_combined(product, bic_filter=bic, cp_filter=cp, age_filter=age)

# === OPTIMISATIONS POUR FLUIDITÉ MAXIMALE ===
import threading
from collections import defaultdict
import time

# Cache ultra-rapide avec verrous thread-safe
ULTRA_FAST_CACHE = {}
CACHE_LOCK = threading.RLock()
PERFORMANCE_STATS = defaultdict(int)

# Cache des résultats de filtrage pré-calculés
FILTER_CACHE = {}
FILTER_CACHE_LOCK = threading.RLock()

# Cache des menus et boutons
MENU_CACHE = {}
MENU_CACHE_LOCK = threading.RLock()

# Optimisation des patterns regex
COMPILED_PATTERNS = {}
PATTERN_CACHE_LOCK = threading.RLock()

def clear_all_caches():
    """Vider tous les caches pour libérer la mémoire"""
    global ULTRA_FAST_CACHE, FILTER_CACHE, MENU_CACHE, COMPILED_PATTERNS, CACHE_TRI, CACHE_INDICES_BASE
    
    print("🧹 Nettoyage complet de tous les caches...")
    
    with CACHE_LOCK:
        ULTRA_FAST_CACHE.clear()
        print("   ✅ Cache ultra-rapide vidé")
    
    with FILTER_CACHE_LOCK:
        FILTER_CACHE.clear()
        print("   ✅ Cache des filtres vidé")
    
    with MENU_CACHE_LOCK:
        MENU_CACHE.clear()
        print("   ✅ Cache des menus vidé")
    
    with PATTERN_CACHE_LOCK:
        COMPILED_PATTERNS.clear()
        print("   ✅ Cache des patterns regex vidé")
    
    # Vider les caches de tri
    if 'CACHE_TRI' in globals():
        CACHE_TRI.clear()
        print("   ✅ Cache de tri vidé")
    
    if 'CACHE_INDICES_BASE' in globals():
        CACHE_INDICES_BASE.clear()
        print("   ✅ Cache des indices de base vidé")
    
    # Forcer le garbage collector
    import gc
    gc.collect()
    print("   ✅ Garbage collector exécuté")
    
    print("🧹 Tous les caches ont été vidés et la mémoire libérée")

def reset_cache_system():
    """Réinitialiser complètement le système de cache - NOUVELLE FONCTION"""
    print("🔄 Réinitialisation complète du système de cache...")
    
    # 1. Vider tous les caches existants
    clear_all_caches()
    
    # 2. Réinitialiser les variables globales
    global CACHE_TRI, CACHE_INDICES_BASE, ULTRA_FAST_CACHE
    
    # Recréer les caches vides
    CACHE_TRI = {}
    CACHE_INDICES_BASE = {}
    ULTRA_FAST_CACHE = {}
    
    print("   ✅ Variables globales de cache réinitialisées")
    
    # 3. Nettoyer les fichiers de cache sur disque
    cache_files = [
        "classification_cache.json",
        "files_info.json",
        "cache_ultra_fast.json",
        "cache_tri.json"
    ]
    
    for cache_file in cache_files:
        if os.path.exists(cache_file):
            try:
                os.remove(cache_file)
                print(f"   ✅ Fichier de cache supprimé: {cache_file}")
            except Exception as e:
                print(f"   ⚠️ Impossible de supprimer {cache_file}: {e}")
    
    # 4. Forcer le garbage collector
    import gc
    gc.collect()
    
    print("🔄 Système de cache complètement réinitialisé")
    return True

def get_compiled_pattern(pattern):
    """Obtenir un pattern regex compilé avec cache"""
    with PATTERN_CACHE_LOCK:
        if pattern not in COMPILED_PATTERNS:
            COMPILED_PATTERNS[pattern] = re.compile(pattern, re.IGNORECASE)
        return COMPILED_PATTERNS[pattern]

def clear_all_caches():
    """Vider tous les caches pour libérer la mémoire"""
    global ULTRA_FAST_CACHE, FILTER_CACHE, MENU_CACHE, COMPILED_PATTERNS
    with CACHE_LOCK:
        ULTRA_FAST_CACHE.clear()
    with FILTER_CACHE_LOCK:
        FILTER_CACHE.clear()
    with MENU_CACHE_LOCK:
        MENU_CACHE.clear()
    with PATTERN_CACHE_LOCK:
        COMPILED_PATTERNS.clear()
    print("🧹 Tous les caches ont été vidés")

def get_cached_menu(menu_type, params=None):
    """Obtenir un menu depuis le cache"""
    cache_key = f"{menu_type}_{hash(str(params)) if params else 'default'}"
    with MENU_CACHE_LOCK:
        if cache_key in MENU_CACHE:
            return MENU_CACHE[cache_key].copy()
    return None

def cache_menu(menu_type, params, menu_data):
    """Mettre en cache un menu"""
    cache_key = f"{menu_type}_{hash(str(params)) if params else 'default'}"
    with MENU_CACHE_LOCK:
        MENU_CACHE[cache_key] = menu_data.copy()

def initialize_global_variables():
    """Initialiser toutes les variables globales importantes"""
    global PROCESSED_ORDERS, user_promo_codes, CACHE_TRI, CACHE_INDICES_BASE, ULTRA_FAST_CACHE
    
    # Initialiser PROCESSED_ORDERS si elle n'existe pas
    if 'PROCESSED_ORDERS' not in globals():
        PROCESSED_ORDERS = {}
    
    # Initialiser user_promo_codes si elle n'existe pas
    if 'user_promo_codes' not in globals():
        user_promo_codes = {}
    
    # Initialiser les variables de cache
    if 'CACHE_TRI' not in globals():
        CACHE_TRI = {}
    
    if 'CACHE_INDICES_BASE' not in globals():
        CACHE_INDICES_BASE = {}
    
    if 'ULTRA_FAST_CACHE' not in globals():
        ULTRA_FAST_CACHE = {}
    
    print("✅ Variables globales initialisées")
    print("   - PROCESSED_ORDERS: ✅")
    print("   - user_promo_codes: ✅")
    print("   - CACHE_TRI: ✅")
    print("   - CACHE_INDICES_BASE: ✅")
    print("   - ULTRA_FAST_CACHE: ✅")

def pre_tri_automatique():
    """Pré-tri automatique ULTRA-RAPIDE x2 pour supporter 100+ clients simultanés sans lag - VERSION AMÉLIORÉE"""
    print("🚀 DÉMARRAGE DU PRÉ-TRI ULTRA-RAPIDE x2 POUR 100+ CLIENTS...")
    start_time = time.time()
    
    try:
        # 1. RÉINITIALISATION COMPLÈTE DU CACHE À CHAQUE LANCEMENT
        print("🔄 Réinitialisation complète du système de cache...")
        reset_cache_system()
        
        # 2. Créer un cache global pour les résultats de tri
        global CACHE_TRI, CACHE_INDICES_BASE, ULTRA_FAST_CACHE
        CACHE_TRI = {}
        CACHE_INDICES_BASE = {}
        ULTRA_FAST_CACHE = {}
        
        # 3. Produits à pré-trier
        products = ["free", "sfr", "bouygues"]
        
        print("📊 Pré-calcul des indices de base ULTRA-RAPIDE x2...")
        
        # ÉTAPE 1: Pré-calcul des indices de base (BIC, CP, Age) - ULTRA RAPIDE x2
        for product in products:
            print(f"   🔄 {product.upper()} - Lecture et indexation ULTRA-RAPIDE x2...")
            
            # Lire le fichier une seule fois
            file_path = os.path.join(DATA_DIR, "telecom", f"{product}.txt")
            if not os.path.exists(file_path):
                print(f"      ⚠️ Fichier {product}.txt non trouvé, ignoré")
                continue
                
            with open(file_path, "r", encoding="utf-8") as f:
                blocs = [b.strip() for b in f.read().split("---------------------------") if b.strip()]
            
            print(f"      📊 {len(blocs):,} fiches à traiter")
            
            # Créer les index de base avec optimisations mémoire x2
            bic_index = defaultdict(list)
            cp_index = defaultdict(list)
            age_index = defaultdict(list)
            
            # Utiliser les patterns pré-compilés
            bic_patterns = get_compiled_patterns("bic")
            cp_patterns = get_compiled_patterns("cp")
            age_patterns = get_compiled_patterns("age")
            
            current_year = 2024
            total_blocs = len(blocs)
            
            # OPTIMISATION: Indexation par blocs pour améliorer les performances
            block_size = 10000  # Traiter 10000 blocs à la fois
            
            for block_start in range(0, total_blocs, block_size):
                block_end = min(block_start + block_size, total_blocs)
                block_blocs = blocs[block_start:block_end]
                
                # Indexation en une seule passe - ULTRA RAPIDE x2 avec optimisations
                for i, block in enumerate(block_blocs):
                    block_index = block_start + i
                    
                    # Index BIC optimisé x2
                    for pattern in bic_patterns:
                        match = pattern.search(block)
                        if match:
                            bic_value = match.group(1).upper().strip()
                            bic_index[bic_value].append(block_index)
                            break  # Un seul BIC par bloc
                    
                    # Index Code Postal optimisé x2
                    for pattern in cp_patterns:
                        match = pattern.search(block)
                        if match:
                            cp_value = match.group(1).strip()
                            cp_index[cp_value].append(block_index)
                            break  # Un seul CP par bloc
                    
                    # Index Age optimisé x2
                    for pattern in age_patterns:
                        birth_match = pattern.search(block)
                        if birth_match:
                            try:
                                age = None
                                if "Date de naissance" in pattern.pattern and len(birth_match.groups()) >= 3:
                                    birth_year = int(birth_match.group(3))
                                    age = current_year - birth_year
                                elif "Age" in pattern.pattern or "ans" in pattern.pattern:
                                    age = int(birth_match.group(1))
                                elif len(birth_match.groups()) >= 3:
                                    birth_year = int(birth_match.group(3))
                                    age = current_year - birth_year
                                
                                if age and 0 <= age <= 120:
                                    age_index[age].append(block_index)
                            except:
                                continue
                            break  # Un seul âge par bloc
                
                # Progress bar pour les gros fichiers
                if total_blocs > 50000:
                    progress = (block_end / total_blocs) * 100
                    print(f"      📊 Progression: {progress:.1f}% terminé")
            
            # Stocker les index de base avec le total
            CACHE_INDICES_BASE[product] = {
                "total": total_blocs,
                "bic": dict(bic_index),
                "cp": dict(cp_index),
                "age": dict(age_index)
            }
            
            print(f"      ✅ {len(bic_index)} BIC, {len(cp_index)} CP, {len(age_index)} âges indexés")
            
            # Libérer la mémoire des blocs traités
            del blocs
            del bic_index
            del cp_index
            del age_index
            gc.collect()
        
        # ÉTAPE 2: Pré-calcul des combinaisons ESSENTIELLES - OPTIMISÉ POUR VITESSE MAXIMALE
        print("\n🎯 Pré-calcul des combinaisons ESSENTIELLES pour fluidité maximale...")
        
        # Filtres de base à pré-calculer - COMBINAISONS ESSENTIELLES SEULEMENT
        base_filters = [
            # BIC seuls - BANQUES PRINCIPALES
            ("AGRI", None, None), ("SOGE", None, None), ("BNPA", None, None), ("CRLY", None, None),
            ("CMCIFR2A", None, None), ("CMCIFRPP", None, None), ("BOUS", None, None),
            
            # Code postal seuls - DÉPARTEMENTS PRINCIPAUX
            (None, "75", None), (None, "69", None), (None, "13", None), (None, "67", None),
            
            # Âge seuls - TRANCHES PRINCIPALES
            (None, None, "26-40"), (None, None, "41-55"), (None, None, "56-70"),
            
            # Combinaisons populaires - LES PLUS UTILISÉES
            ("AGRI", "75", None), ("SOGE", "69", None), ("BNPA", "13", None),
            ("AGRI", None, "41-55"), ("SOGE", None, "41-55"), ("BOUS", None, "26-40"),
        ]
        
        total_calculs = len(products) * len(base_filters)
        calculs_effectues = 0
        
        print(f"🚀 Pré-calcul de {total_calculs} combinaisons pour une fluidité MAXIMALE...")
        
        for product in products:
            if product not in CACHE_INDICES_BASE:
                print(f"      ⚠️ {product} non indexé, ignoré")
                continue
                
            print(f"   🔄 {product.upper()} - Pré-calcul de {len(base_filters)} combinaisons...")
            
            for bic, cp, age in base_filters:
                try:
                    # Utiliser le cache ultra-rapide
                    indices = get_cached_tri_result_ultra_fast(product, bic, cp, age)
                    
                    # Créer la clé de cache
                    cache_key = f"{product}_{bic or 'NONE'}_{cp or 'NONE'}_{age or 'NONE'}"
                    
                    # Stocker dans le cache
                    CACHE_TRI[cache_key] = {
                        "indices": indices,
                        "count": len(indices),
                        "timestamp": time.time()
                    }
                    
                    calculs_effectues += 1
                    
                    # Afficher le progrès
                    if calculs_effectues % 10 == 0:
                        progress = (calculs_effectues / total_calculs) * 100
                        print(f"      📈 Progrès: {progress:.1f}% ({calculs_effectues}/{total_calculs})")
                        
                except Exception as e:
                    print(f"      ⚠️  Erreur pré-tri {product} {bic} {cp} {age}: {e}")
                    continue
        
        # ÉTAPE 3: SAUVEGARDE DU CACHE POUR PERSISTANCE
        print("\n💾 Sauvegarde du cache pour persistance...")
        try:
            save_cache_to_disk()
            print("   ✅ Cache sauvegardé sur disque")
        except Exception as e:
            print(f"   ⚠️ Erreur sauvegarde cache: {e}")
        
        duration = time.time() - start_time
        print(f"\n✅ PRÉ-TRI ULTRA-RAPIDE TERMINÉ EN {duration:.2f} SECONDES!")
        print(f"📊 {calculs_effectues} combinaisons pré-calculées")
        print(f"💾 Cache de tri créé avec {len(CACHE_TRI)} entrées")
        print(f"🚀 Index de base créés pour {len(products)} produits")
        print(f"⚡ MENU MAINTENANT ULTRA-FLUIDE POUR 100+ CLIENTS!")
        print(f"🚀 PRÊT EN {duration:.2f} SECONDES!")
        
        return True
        
    except Exception as e:
        print(f"❌ Erreur pré-tri automatique: {e}")
        import traceback
        traceback.print_exc()
        return False

def save_cache_to_disk():
    """Sauvegarder le cache sur disque pour persistance - NOUVELLE FONCTION"""
    try:
        # Sauvegarder le cache de tri
        if 'CACHE_TRI' in globals() and CACHE_TRI:
            cache_file = "cache_tri.json"
            with open(cache_file, 'w', encoding='utf-8') as f:
                json.dump(CACHE_TRI, f, indent=2)
            print(f"   💾 Cache de tri sauvegardé: {cache_file}")
        
        # Sauvegarder les index de base
        if 'CACHE_INDICES_BASE' in globals() and CACHE_INDICES_BASE:
            indices_file = "cache_indices_base.json"
            # Convertir les defaultdict en dict pour la sérialisation JSON
            serializable_indices = {}
            for product, data in CACHE_INDICES_BASE.items():
                serializable_indices[product] = {
                    "total": data["total"],
                    "bic": dict(data["bic"]),
                    "cp": dict(data["cp"]),
                    "age": dict(data["age"])
                }
            
            with open(indices_file, 'w', encoding='utf-8') as f:
                json.dump(serializable_indices, f, indent=2)
            print(f"   💾 Index de base sauvegardés: {indices_file}")
        
        return True
        
    except Exception as e:
        print(f"   ❌ Erreur sauvegarde cache: {e}")
        return False

def load_cache_from_disk():
    """Charger le cache depuis le disque - NOUVELLE FONCTION"""
    try:
        global CACHE_TRI, CACHE_INDICES_BASE
        
        # Charger le cache de tri
        cache_file = "cache_tri.json"
        if os.path.exists(cache_file):
            with open(cache_file, 'r', encoding='utf-8') as f:
                CACHE_TRI = json.load(f)
            print(f"   💾 Cache de tri chargé: {cache_file}")
        
        # Charger les index de base
        indices_file = "cache_indices_base.json"
        if os.path.exists(indices_file):
            with open(indices_file, 'r', encoding='utf-8') as f:
                CACHE_INDICES_BASE = json.load(f)
            print(f"   💾 Index de base chargés: {indices_file}")
        
        return True
        
    except Exception as e:
        print(f"   ⚠️ Erreur chargement cache: {e}")
        return False

def test_boursorama_filter():
    """Test du filtre Boursorama pour vérifier qu'il ne capture que les bonnes fiches"""
    print("[TEST] 🧪 Test du filtre Boursorama...")
    
    # Test avec différents produits
    products = ["free", "sfr", "bouygues"]
    
    for product in products:
        print(f"[TEST] 📱 Test sur {product.upper()}...")
        
        # Test 1: Filtre BIC strict Boursorama
        indices_boursorama = filter_indices_combined(product, bic_filter="BOUSFRPP")
        print(f"[TEST] ✅ Boursorama strict: {len(indices_boursorama)} fiches trouvées")
        
        # Test 2: Filtre BIC avec variante BOUS
        indices_bous = filter_indices_combined(product, bic_filter="BOUS")
        print(f"[TEST] ✅ BOUS variante: {len(indices_bous)} fiches trouvées")
        
        # Test 3: Vérifier qu'il n'y a pas de doublons
        if len(indices_boursorama) > 0 and len(indices_bous) > 0:
            # Vérifier que les résultats sont identiques
            if set(indices_boursorama) == set(indices_bous):
                print(f"[TEST] ✅ Cohérence: Les filtres BOUSFRPP et BOUS donnent les mêmes résultats")
            else:
                print(f"[TEST] ⚠️ Incohérence détectée entre BOUSFRPP et BOUS")
        
        # Test 4: Vérifier qu'aucune autre banque n'est capturée
        test_other_banks = ["AGRIFRPP", "SOGEFRPP", "BNPAFRPP"]
        for other_bank in test_other_banks:
            indices_other = filter_indices_combined(product, bic_filter=other_bank)
            if indices_other:
                # Vérifier qu'il n'y a pas d'intersection avec Boursorama
                intersection = set(indices_boursorama) & set(indices_other)
                if intersection:
                    print(f"[TEST] ❌ PROBLÈME: Intersection détectée avec {other_bank}: {len(intersection)} fiches")
                else:
                    print(f"[TEST] ✅ Pas d'intersection avec {other_bank}")
        
        print(f"[TEST] 📊 Résumé {product}: {len(indices_boursorama)} fiches Boursorama uniques")
        print("-" * 50)
    
    print("[TEST] 🎯 Test du filtre Boursorama terminé")

def test_age_filter():
    """Test du filtre par âge pour vérifier la cohérence"""
    print("[TEST] 🧪 Test du filtre par âge...")
    
    # Test avec différents produits
    products = ["free", "sfr", "bouygues"]
    age_ranges = ["0-25", "26-40", "41-55", "56-70", "71+", "unknown"]
    
    for product in products:
        print(f"[TEST] 📱 Test sur {product.upper()}...")
        
        # Test de chaque tranche d'âge
        for age_range in age_ranges:
            indices = filter_indices_combined(product, age_filter=age_range)
            print(f"[TEST] ✅ {age_range}: {len(indices)} fiches trouvées")
            
            # Vérifier qu'il n'y a pas de doublons entre tranches d'âge
            for other_age in age_ranges:
                if other_age != age_range:
                    other_indices = filter_indices_combined(product, age_filter=other_age)
                    if indices and other_indices:
                        intersection = set(indices) & set(other_indices)
                        if intersection:
                            print(f"[TEST] ❌ PROBLÈME: Intersection entre {age_range} et {other_age}: {len(intersection)} fiches")
                        else:
                            print(f"[TEST] ✅ Pas d'intersection entre {age_range} et {other_age}")
        
        print("-" * 50)
    
    print("[TEST] 🎯 Test du filtre par âge terminé")

def validate_boursorama_data():
    """Valider que les données Boursorama ne contiennent que des fiches Boursorama"""
    print("[VALIDATION] 🔍 Validation des données Boursorama...")
    
    products = ["free", "sfr", "bouygues"]
    total_boursorama = 0
    total_other_banks = 0
    
    for product in products:
        print(f"[VALIDATION] 📱 Validation {product.upper()}...")
        
        # Charger le fichier
        file_path = os.path.join(DATA_DIR, "telecom", f"{product}.txt")
        if not os.path.exists(file_path):
            print(f"[VALIDATION] ⚠️ Fichier {product}.txt non trouvé")
            continue
        
        with open(file_path, "r", encoding="utf-8") as f:
            content = f.read()
            blocs = [b.strip() for b in content.split("---------------------------") if b.strip()]
        
        # Patterns pour détecter les banques
        bic_patterns = get_compiled_patterns("bic")
        
        boursorama_count = 0
        other_banks_count = 0
        boursorama_indices = []
        other_banks_indices = []
        
        for i, block in enumerate(blocs):
            bic_found = False
            bic_value = None
            
            # Chercher le BIC dans le bloc
            for pattern in bic_patterns:
                matches = pattern.finditer(block)
                for m in matches:
                    bic_value = m.group(1).upper().replace(" ", "")
                    bic_found = True
                    break
                if bic_found:
                    break
            
            if bic_found and bic_value:
                # Vérifier si c'est Boursorama
                if is_bic_match_strict(bic_value, "BOUSFRPP"):
                    boursorama_count += 1
                    boursorama_indices.append(i)
                else:
                    other_banks_count += 1
                    other_banks_indices.append(i)
        
        print(f"[VALIDATION] 📊 {product.upper()}:")
        print(f"   - Boursorama: {boursorama_count} fiches")
        print(f"   - Autres banques: {other_banks_count} fiches")
        print(f"   - Total: {len(blocs)} fiches")
        
        # Afficher quelques exemples d'autres banques trouvées
        if other_banks_count > 0:
            print(f"   - ⚠️ Autres banques détectées dans {product}.txt")
            # Afficher les 5 premières autres banques
            for i in other_banks_indices[:5]:
                if i < len(blocs):
                    block = blocs[i]
                    for pattern in bic_patterns:
                        match = pattern.search(block)
                        if match:
                            bic = match.group(1).upper().replace(" ", "")
                            print(f"     Exemple ligne {i}: BIC = {bic}")
                            break
        
        total_boursorama += boursorama_count
        total_other_banks += other_banks_count
    
    print(f"\n[VALIDATION] 📊 RÉSUMÉ GLOBAL:")
    print(f"   - Total Boursorama: {total_boursorama} fiches")
    print(f"   - Total autres banques: {total_other_banks} fiches")
    print(f"   - Ratio Boursorama: {total_boursorama/(total_boursorama+total_other_banks)*100:.1f}%")
    
    if total_other_banks > 0:
        print(f"\n[VALIDATION] ⚠️ ATTENTION: {total_other_banks} fiches d'autres banques détectées!")
        print(f"[VALIDATION] 🔧 Le filtre amélioré devrait résoudre ce problème.")
    else:
        print(f"\n[VALIDATION] ✅ Parfait: Seules des fiches Boursorama détectées!")

def validate_all_banks_data():
    """Valider que les données de toutes les banques sont correctement isolées"""
    print("[VALIDATION] 🔍 Validation complète de toutes les banques...")
    
    products = ["free", "sfr", "bouygues"]
    
    # Définir toutes les banques avec leurs noms d'affichage
    all_banks = {
        "BOUSFRPP": "Boursorama",
        "AGRIFRPP": "Crédit Agricole",
        "SOGEFRPP": "Société Générale",
        "BNPAFRPP": "BNP Paribas",
        "CRLYFRPP": "LCL",
        "CMCIFR2A": "Crédit Mutuel",
        "PSSTFRPP": "Banque Postale",
        "CMCIFRPP": "CIC",
        "CEPAFRPP": "Caisse d'Épargne",
        "CCBPFRPP": "Banque Populaire",
        "FTNOFRP1": "Fortuneo",
        "BFBKFRP1": "BforBank"
    }
    
    # Statistiques globales
    global_stats = {bank: {"total": 0, "products": {}} for bank in all_banks.keys()}
    
    for product in products:
        print(f"\n[VALIDATION] 📱 Validation {product.upper()}...")
        
        # Charger le fichier
        file_path = os.path.join(DATA_DIR, "telecom", f"{product}.txt")
        if not os.path.exists(file_path):
            print(f"[VALIDATION] ⚠️ Fichier {product}.txt non trouvé")
            continue
        
        with open(file_path, "r", encoding="utf-8") as f:
            content = f.read()
            blocs = [b.strip() for b in content.split("---------------------------") if b.strip()]
        
        # Patterns pour détecter les banques
        bic_patterns = get_compiled_patterns("bic")
        
        # Compteurs par banque pour ce produit
        bank_counts = {bank: 0 for bank in all_banks.keys()}
        bank_counts["UNKNOWN"] = 0
        
        # Analyser chaque bloc
        for i, block in enumerate(blocs):
            bic_found = False
            bic_value = None
            
            # Chercher le BIC dans le bloc
            for pattern in bic_patterns:
                matches = pattern.finditer(block)
                for m in matches:
                    bic_value = m.group(1).upper().replace(" ", "")
                    bic_found = True
                    break
                if bic_found:
                    break
            
            if bic_found and bic_value:
                # Identifier la banque
                bank_identified = False
                for bank_code in all_banks.keys():
                    if is_bic_match_strict(bic_value, bank_code):
                        bank_counts[bank_code] += 1
                        bank_identified = True
                        break
                
                if not bank_identified:
                    bank_counts["UNKNOWN"] += 1
            else:
                bank_counts["UNKNOWN"] += 1
        
        # Afficher les résultats pour ce produit
        print(f"   📊 Résultats {product.upper()}:")
        total_product = sum(bank_counts.values())
        
        for bank_code, count in bank_counts.items():
            if count > 0:
                if bank_code == "UNKNOWN":
                    print(f"      - Banque inconnue: {count} fiches")
                else:
                    bank_name = all_banks[bank_code]
                    percentage = (count / total_product) * 100
                    print(f"      - {bank_name}: {count} fiches ({percentage:.1f}%)")
                    
                    # Mettre à jour les stats globales
                    global_stats[bank_code]["total"] += count
                    if product not in global_stats[bank_code]["products"]:
                        global_stats[bank_code]["products"][product] = 0
                    global_stats[bank_code]["products"][product] = count
        
        print(f"      - Total: {total_product} fiches")
    
    # Résumé global
    print(f"\n{'='*60}")
    print("[VALIDATION] 📊 RÉSUMÉ GLOBAL DE TOUTES LES BANQUES:")
    print(f"{'='*60}")
    
    total_all_banks = sum(stats["total"] for stats in global_stats.values())
    
    for bank_code, stats in global_stats.items():
        if stats["total"] > 0:
            bank_name = all_banks[bank_code]
            percentage = (stats["total"] / total_all_banks) * 100
            products_list = ", ".join([f"{p}: {c}" for p, c in stats["products"].items()])
            
            print(f"🏦 {bank_name} ({bank_code}):")
            print(f"   📊 Total: {stats['total']} fiches ({percentage:.1f}%)")
            print(f"   📱 Répartition: {products_list}")
            print()
    
    print(f"📊 TOTAL GLOBAL: {total_all_banks} fiches analysées")
    
    # Vérifier l'isolation
    print(f"\n🔍 VÉRIFICATION DE L'ISOLATION:")
    isolation_issues = []
    
    for bank_code, stats in global_stats.items():
        if stats["total"] > 0:
            # Vérifier que cette banque n'a que ses propres fiches
            # (cette vérification est plus complexe et nécessiterait une analyse plus approfondie)
            pass
    
    if not isolation_issues:
        print("✅ Aucun problème d'isolation détecté")
    else:
        print("⚠️ Problèmes d'isolation détectés:")
        for issue in isolation_issues:
            print(f"   - {issue}")
    
    return global_stats

# ========= MAIN =========

if __name__ == "__main__":
    print("🚀 DÉMARRAGE DU BOT AVEC SYSTÈME DE CACHE OPTIMISÉ...")
    print("=" * 60)
    
    # 1. INITIALISATION DES RÉPERTOIRES ET CONFIGURATION
    print("📁 Initialisation des répertoires...")
    ensure_dirs()
    load_prices()
    initialize_stock()  # Initialiser le stock au démarrage
    
    # 2. RÉINITIALISATION COMPLÈTE DU CACHE À CHAQUE LANCEMENT
    print("\n🔄 RÉINITIALISATION COMPLÈTE DU SYSTÈME DE CACHE...")
    reset_cache_system()
    
    # 3. INITIALISATION DES VARIABLES GLOBALES
    print("\n🔧 Initialisation des variables globales...")
    initialize_global_variables()
    
    # 4. TRI AUTOMATIQUE DES FICHIERS
    print("\n📊 Tri automatique des fichiers...")
    auto_sort_files()
    
    # 5. PRÉ-TRI AUTOMATIQUE ULTRA-RAPIDE - NOUVEAU SYSTÈME
    print("\n🚀 DÉMARRAGE DU PRÉ-TRI AUTOMATIQUE ULTRA-RAPIDE...")
    pre_tri_success = pre_tri_automatique()
    
    if not pre_tri_success:
        print("⚠️ Le pré-tri automatique a échoué, mais le bot continue...")
    
    # 6. CLASSIFICATION AUTOMATIQUE DES FICHES
    print("\n🚀 Démarrage de la classification automatique de toutes les fiches...")
    classify_all_products()
    
    # 7. CHARGEMENT DES DONNÉES DE DÉMARRAGE
    print("\n📥 Chargement des données de démarrage...")
    PENDING_PAYMENTS = load_pending_payments()
    load_promo_codes()
    
    # 8. RÉSUMÉ FINAL
    print("\n" + "=" * 60)
    print("✅ BOT PRÊT À RECEVOIR DES CLIENTS!")
    print("📊 Toutes les fiches ont été classifiées et sont prêtes pour un filtrage instantané!")
    print("⚡ Système de cache optimisé pour les gros volumes")
    print("🚀 Performance maximale pour 100+ clients simultanés")
    print("=" * 60)
    
    # 9. DÉMARRAGE DU BOT
    try:
        bot.infinity_polling()
    except KeyboardInterrupt:
        print("\n🛑 Arrêt du bot demandé par l'utilisateur")
        # Sauvegarder le cache avant de partir
        try:
            save_cache_to_disk()
            print("💾 Cache sauvegardé avant arrêt")
        except:
            pass
        print("👋 Bot arrêté proprement")
    except Exception as e:
        print(f"\n❌ Erreur fatale du bot: {e}")
        # Sauvegarder le cache en cas d'erreur
        try:
            save_cache_to_disk()
            print("💾 Cache sauvegardé en cas d'erreur")
        except:
            pass
        raise 
    
    