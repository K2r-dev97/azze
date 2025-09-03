#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Configuration du bot Telegram
"""

# Configuration du bot
BOT_TOKEN = "YOUR_BOT_TOKEN_HERE"  # Remplacez par votre vrai token
DEBUG_MODE = True  # Mode debug activé
ENABLE_REGEX_CACHING = True  # Cache des patterns regex
ENABLE_AUTO_SORT = True  # Tri automatique des fichiers
ENABLE_STOCK_MONITORING = True  # Surveillance du stock
ENABLE_AUTO_DELETE = True  # Suppression automatique des messages
ENABLE_PAYMENT_MONITORING = True  # Surveillance des paiements
ENABLE_DAILY_SUMMARY = True  # Résumé quotidien
ENABLE_BACKGROUND_TASKS = True  # Tâches en arrière-plan

# Configuration des groupes et utilisateurs admin
ADMIN_GROUP_ID = -4863989948
ADMIN_USER_ID = 7032464189
ADMIN_USER_ID_2 = 7433846654

# Configuration des répertoires
DATA_DIR = "data"
SALES_DIR = "ventes"

# Configuration des prix
PRICE = {
    "telecom": {
        "free": 0.1,
        "sfr": 0.15,
        "bouygues": 0.5
    }
}

# Configuration des codes promo
VALID_PROMOS = {
    "PROMO10": 10,
    "PROMO20": 20,
    "VIP50": 50
}

# Configuration du support
SUPPORT_CONTACT = "@support_contact"

# Configuration des notifications
NOTIFICATION_CONFIG = {
    "admin_group_id": ADMIN_GROUP_ID,
    "auto_delete": True,
    "delete_after": 300,
    "delivery_notifications": True,
    "stock_notifications": True,
    "payment_notifications": True
}

# Configuration des filtres
FILTER_CONFIG = {
    "bic_patterns": [
        r"BIC[:\s]*([A-Z]{6}[A-Z0-9]{2}[A-Z0-9]{3})",
        r"SWIFT[:\s]*([A-Z]{6}[A-Z0-9]{2}[A-Z0-9]{3})",
        r"([A-Z]{6}[A-Z0-9]{2}[A-Z0-9]{3})"
    ],
    "cp_patterns": [
        # Patterns pour code postal complet (5 chiffres)
        r"CP[:\s]*(\d{5})",
        r"Code[:\s]*Postal[:\s]*(\d{5})",
        r"Code[:\s]*Postal[:\s]*(\d{2,5})",  # Permet 2-5 chiffres
        r"(\d{5})",  # Code postal complet
        
        # Patterns pour début de code postal (2-4 chiffres)
        r"CP[:\s]*(\d{2,4})",
        r"Code[:\s]*Postal[:\s]*(\d{2,4})",
        r"(\d{2,4})",  # Début de code postal
        
        # Patterns génériques pour trouver des codes postaux
        r"(\d{2,5})",  # 2 à 5 chiffres consécutifs
        r"(\d{2})\s*(\d{3})",  # XX XXX (format séparé)
        r"(\d{2})\s*(\d{2})\s*(\d{1})"  # XX XX X (format séparé)
    ],
    "age_patterns": [
        # Format exact utilisé dans les fiches - PRIORITÉ MAXIMALE
        r"Date de naissance[:\s]*(\d{1,2})/(\d{1,2})/(\d{4})",  # Date de naissance : DD/MM/YYYY
        r"Date de naissance[:\s]*(\d{1,2})-(\d{1,2})-(\d{4})",  # Date de naissance : DD-MM-YYYY
        
        # Formats alternatifs - PRIORITÉ ÉLEVÉE
        r"Naissance[:\s]*(\d{1,2})/(\d{1,2})/(\d{4})",  # Naissance: DD/MM/YYYY
        r"Naissance[:\s]*(\d{1,2})-(\d{1,2})-(\d{4})",  # Naissance: DD-MM-YYYY
        r"Né[:\s]*le[:\s]*(\d{1,2})/(\d{1,2})/(\d{4})",  # Né le: DD/MM/YYYY
        r"Née[:\s]*le[:\s]*(\d{1,2})/(\d{1,2})/(\d{4})",  # Née le: DD/MM/YYYY
        
        # Formats de date génériques - PRIORITÉ MOYENNE
        r"(\d{1,2})/(\d{1,2})/(\d{4})",  # DD/MM/YYYY
        r"(\d{4})-(\d{1,2})-(\d{1,2})",  # YYYY-MM-DD
        r"(\d{1,2})-(\d{1,2})/(\d{4})",  # DD-MM/YYYY
        r"(\d{4})/(\d{1,2})/(\d{1,2})",  # YYYY/MM/DD
        r"(\d{1,2})\.(\d{1,2})\.(\d{4})",  # DD.MM.YYYY
        r"(\d{4})\.(\d{1,2})\.(\d{4})",   # YYYY.MM.DD
        
        # Formats d'âge directs - PRIORITÉ BASSE (fallback)
        r"Age[:\s]*(\d{1,3})",  # Age: XX
        r"(\d{1,3})\s*ans",     # XX ans
        r"(\d{1,3})\s*an",      # X an
    ]
}

# Configuration des fichiers de données
DATA_FILES = {
    "free": "data/telecom/free.txt",
    "sfr": "data/telecom/sfr.txt",
    "bouygues": "data/telecom/bouygues.txt"
}

# Configuration des limites
LIMITS = {
    "max_quantity": 100,
    "max_price": 100.0,
    "session_timeout": 3600
}

# Configuration des messages
MESSAGES = {
    "welcome": "Bienvenue sur le bot de vente de fiches !",
    "error": "Une erreur s'est produite. Veuillez réessayer.",
    "success": "Opération réussie !",
    "not_found": "Aucun résultat trouvé."
}

# Configuration des patterns regex compilés
import re

def should_log(level):
    """Vérifier si un niveau de log doit être affiché"""
    return DEBUG_MODE or level in ["ERROR", "WARNING", "CRITICAL"]

def get_performance_message(operation, duration):
    """Obtenir un message de performance"""
    return f"✅ {operation}: {duration:.2f}s"

def clear_caches():
    """Vider les caches"""
    print("[INFO] Caches vidés")

def get_compiled_patterns(pattern_type):
    """Obtenir les patterns regex compilés pour un type donné"""
    if pattern_type == "bic":
        return [re.compile(pattern, re.IGNORECASE) for pattern in FILTER_CONFIG["bic_patterns"]]
    elif pattern_type == "cp":
        return [re.compile(pattern, re.IGNORECASE) for pattern in FILTER_CONFIG["cp_patterns"]]
    elif pattern_type == "age":
        return [re.compile(pattern, re.IGNORECASE) for pattern in FILTER_CONFIG["age_patterns"]]
    else:
        return []

# Configuration des logs
LOG_CONFIG = {
    "level": "INFO",
    "format": "%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    "file": "bot.log"
}

# Configuration de la sécurité
SECURITY_CONFIG = {
    "max_requests_per_minute": 60,
    "blocked_users": [],
    "allowed_commands": ["start", "help", "buy", "status"]
}

# Configuration des webhooks (si utilisé)
WEBHOOK_CONFIG = {
    "enabled": False,
    "url": "",
    "port": 8443,
    "certificate": ""
}

# Configuration des tâches en arrière-plan
BACKGROUND_TASKS = {
    "stock_monitoring": True,
    "cleanup_old_files": True,
    "daily_summary": True,
    "payment_monitoring": True
}

# Configuration des délais
DELAYS = {
    "message_cleanup": 300,  # 5 minutes
    "payment_timeout": 3600,  # 1 heure
    "stock_check": 1800,      # 30 minutes
    "daily_summary": 86400    # 24 heures
}

# Configuration des formats
FORMATS = {
    "date": "%Y-%m-%d",
    "time": "%H:%M:%S",
    "datetime": "%Y-%m-%d %H:%M:%S",
    "currency": "€"
}

# Configuration des emojis
EMOJIS = {
    "success": "✅",
    "error": "❌",
    "warning": "⚠️",
    "info": "ℹ️",
    "money": "💰",
    "product": "📦",
    "user": "👤",
    "time": "⏰",
    "location": "📍",
    "bank": "🏦",
    "age": "👴",
    "file": "📁",
    "phone": "📞",
    "track": "🆔",
    "quantity": "🔢",
    "filters": "🔍"
}

# Configuration des couleurs (pour les messages Markdown)
COLORS = {
    "success": "🟢",
    "error": "🔴",
    "warning": "🟡",
    "info": "🔵"
}

# Configuration des types de produits
PRODUCT_TYPES = {
    "telecom": ["free", "sfr", "bouygues"],
    "banking": ["bic", "iban", "swift"],
    "identity": ["passport", "id_card", "driving_license"]
}

# Configuration des validations
VALIDATION_CONFIG = {
    "phone_number": r"^(\+33|0)[1-9](\d{8})$",
    "email": r"^[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}$",
    "track_id": r"^[A-Z0-9]{8,12}$"
}

# Configuration des erreurs
ERROR_MESSAGES = {
    "invalid_product": "Produit invalide. Produits disponibles: {products}",
    "invalid_quantity": "Quantité invalide. Quantité maximale: {max_quantity}",
    "insufficient_stock": "Stock insuffisant. Stock disponible: {available_stock}",
    "payment_failed": "Échec du paiement. Veuillez réessayer.",
    "delivery_failed": "Échec de la livraison. Contactez le support."
}

# Configuration des succès
SUCCESS_MESSAGES = {
    "order_created": "Commande créée avec succès !",
    "payment_received": "Paiement reçu avec succès !",
    "delivery_completed": "Livraison effectuée avec succès !",
    "stock_updated": "Stock mis à jour avec succès !"
}

# Configuration des notifications
NOTIFICATION_TYPES = {
    "new_order": "🆕 NOUVELLE COMMANDE",
    "payment_pending": "⏳ PAIEMENT EN ATTENTE",
    "payment_received": "💳 PAIEMENT REÇU",
    "delivery_confirmed": "✅ LIVRAISON CONFIRMÉE",
    "stock_low": "⚠️ STOCK FAIBLE",
    "error": "❌ ERREUR",
    "info": "ℹ️ INFORMATION"
}

# Configuration des délais de suppression automatique
AUTO_DELETE_DELAYS = {
    "new_order": 600,        # 10 minutes
    "payment_pending": 600,   # 10 minutes
    "payment_received": 600,  # 10 minutes
    "delivery_confirmed": 600, # 10 minutes
    "stock_low": 300,         # 5 minutes
    "error": 300,             # 5 minutes
    "info": 300               # 5 minutes
}

print("✅ Configuration chargée avec succès")
print(f"📱 Groupe admin: {ADMIN_GROUP_ID}")
print(f"👤 Admin 1: {ADMIN_USER_ID}")
print(f"👤 Admin 2: {ADMIN_USER_ID_2}")
print(f"📦 Produits: {', '.join(PRODUCT_TYPES['telecom'])}")
print(f"💰 Prix: {PRICE['telecom']}")
print(f"🎫 Codes promo: {', '.join(VALID_PROMOS.keys())}")
