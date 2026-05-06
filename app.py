"""
ResumeAI — Flask Backend
Provides server-side keyword extraction, ATS scoring, and AI enhancement
using Python NLP libraries (NLTK, pdfplumber, python-docx).
"""

import os
import re
import tempfile
import sys
import sqlite3
import hashlib
import secrets
import uuid
from datetime import datetime, timedelta
from collections import Counter
import nltk

# ── Cloud NLTK data path (works on Render, Railway, Heroku) ───────────────────
_nltk_local = os.path.join(os.path.dirname(__file__), "nltk_data")
os.makedirs(_nltk_local, exist_ok=True)
if _nltk_local not in nltk.data.path:
    nltk.data.path.insert(0, _nltk_local)
# Download any missing packages at startup
for _pkg in ["punkt_tab", "punkt", "stopwords", "wordnet",
             "averaged_perceptron_tagger_eng", "averaged_perceptron_tagger"]:
    try:
        nltk.data.find(f"tokenizers/{_pkg}" if "punkt" in _pkg or "tagger" in _pkg else f"corpora/{_pkg}")
    except LookupError:
        nltk.download(_pkg, download_dir=_nltk_local, quiet=True)
from flask import Flask, request, jsonify
from flask_cors import CORS

# ── Optional heavy-weight imports (graceful fallback) ──────────────────────────
try:
    import pdfplumber
    PDF_SUPPORT = True
except ImportError:
    PDF_SUPPORT = False

try:
    from docx import Document as DocxDocument
    DOCX_SUPPORT = True
except ImportError:
    DOCX_SUPPORT = False

try:
    import nltk
    # NLTK 3.9+ uses punkt_tab instead of punkt for word_tokenize
    _nltk_downloads = {
        "tokenizers/punkt_tab":               "punkt_tab",
        "tokenizers/punkt":                   "punkt",
        "corpora/stopwords":                  "stopwords",
        "corpora/wordnet":                    "wordnet",
        "taggers/averaged_perceptron_tagger_eng": "averaged_perceptron_tagger_eng",
        "taggers/averaged_perceptron_tagger":     "averaged_perceptron_tagger",
    }
    for path, pkg in _nltk_downloads.items():
        try:
            nltk.data.find(path)
        except LookupError:
            nltk.download(pkg, quiet=True)
    from nltk.corpus import stopwords
    from nltk.tokenize import word_tokenize
    from nltk.stem import WordNetLemmatizer
    STOPWORDS = set(stopwords.words("english"))
    LEMMATIZER = WordNetLemmatizer()
    NLTK_AVAILABLE = True
except Exception:
    NLTK_AVAILABLE = False
    STOPWORDS = set()
    LEMMATIZER = None

# ── Flask app setup ────────────────────────────────────────────────────────────
# Force UTF-8 stdout so emoji in JSON responses don't crash on Windows
if sys.stdout.encoding != "utf-8":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

app = Flask(__name__, static_folder=".", static_url_path="")
app.secret_key = os.environ.get("SECRET_KEY", secrets.token_hex(32))
CORS(app, supports_credentials=True)

# ── SQLite Database Setup ──────────────────────────────────────────────────────
DB_PATH = os.path.join(os.path.dirname(__file__), "resumeai.db")

def get_db():
    """Get a thread-local database connection."""
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    return conn

def init_db():
    """Create tables if they don't exist."""
    conn = get_db()
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS users (
            id          TEXT PRIMARY KEY,
            name        TEXT NOT NULL,
            email       TEXT UNIQUE NOT NULL,
            password    TEXT NOT NULL,
            avatar_color TEXT DEFAULT '#7c5cfc',
            created_at  TEXT DEFAULT (datetime('now')),
            updated_at  TEXT DEFAULT (datetime('now'))
        );
        CREATE TABLE IF NOT EXISTS sessions (
            token       TEXT PRIMARY KEY,
            user_id     TEXT NOT NULL,
            expires_at  TEXT NOT NULL,
            created_at  TEXT DEFAULT (datetime('now')),
            FOREIGN KEY (user_id) REFERENCES users(id)
        );
        CREATE TABLE IF NOT EXISTS analysis_history (
            id          TEXT PRIMARY KEY,
            user_id     TEXT NOT NULL,
            score       INTEGER,
            label       TEXT,
            jd_preview  TEXT,
            matched_count INTEGER,
            missing_count INTEGER,
            created_at  TEXT DEFAULT (datetime('now')),
            FOREIGN KEY (user_id) REFERENCES users(id)
        );
    """)
    conn.commit()
    conn.close()

init_db()

# ── Password Hashing ──────────────────────────────────────────────────────────
def hash_password(password: str) -> str:
    """Hash a password using PBKDF2 with a random salt."""
    salt = secrets.token_hex(16)
    h = hashlib.pbkdf2_hmac('sha256', password.encode(), salt.encode(), 100_000)
    return f"{salt}${h.hex()}"

def verify_password(password: str, stored: str) -> bool:
    """Verify a password against a stored hash."""
    try:
        salt, h = stored.split('$', 1)
        check = hashlib.pbkdf2_hmac('sha256', password.encode(), salt.encode(), 100_000)
        return check.hex() == h
    except Exception:
        return False

# ── Session/Token Helpers ─────────────────────────────────────────────────────
def create_session(user_id: str) -> str:
    """Create a new session token for a user."""
    token = secrets.token_urlsafe(48)
    expires = (datetime.utcnow() + timedelta(days=30)).isoformat()
    conn = get_db()
    conn.execute("INSERT INTO sessions (token, user_id, expires_at) VALUES (?, ?, ?)",
                 (token, user_id, expires))
    conn.commit()
    conn.close()
    return token

def get_current_user():
    """Get the current user from the Authorization header."""
    auth = request.headers.get('Authorization', '')
    if not auth.startswith('Bearer '):
        return None
    token = auth[7:]
    conn = get_db()
    row = conn.execute("""
        SELECT u.* FROM users u
        JOIN sessions s ON s.user_id = u.id
        WHERE s.token = ? AND s.expires_at > datetime('now')
    """, (token,)).fetchone()
    conn.close()
    if row:
        return dict(row)
    return None

AVATAR_COLORS = [
    '#7c5cfc', '#c471f5', '#12c2e9', '#22d3a7', '#f4507a',
    '#f59e0b', '#6366f1', '#ec4899', '#14b8a6', '#8b5cf6',
]

# ── Skill/Keyword taxonomy ─────────────────────────────────────────────────────
SKILL_CATEGORIES = {
    "Programming Languages": [
        "python", "java", "javascript", "typescript", "c++", "c#", "go", "rust",
        "ruby", "php", "swift", "kotlin", "scala", "r", "matlab", "perl",
        "bash", "shell", "powershell", "sql", "plsql", "dart", "elixir",
    ],
    "Frontend": [
        "react", "vue", "angular", "svelte", "nextjs", "nuxtjs", "html", "css",
        "sass", "scss", "tailwind", "bootstrap", "webpack", "vite", "babel",
        "redux", "mobx", "jquery", "graphql", "rest", "api", "d3", "threejs",
    ],
    "Backend & APIs": [
        "nodejs", "express", "django", "flask", "fastapi", "spring", "laravel",
        "rails", "nestjs", "gin", "fiber", "rest", "graphql", "grpc", "soap",
        "microservices", "serverless", "lambda",
    ],
    "Cloud & DevOps": [
        "aws", "azure", "gcp", "docker", "kubernetes", "terraform", "ansible",
        "jenkins", "github actions", "ci/cd", "linux", "nginx", "apache",
        "helm", "prometheus", "grafana", "elk", "datadog", "cloudformation",
        "devops", "sre", "devsecops",
    ],
    "Databases": [
        "mysql", "postgresql", "mongodb", "redis", "cassandra", "elasticsearch",
        "dynamodb", "sqlite", "mssql", "oracle", "neo4j", "firebase",
        "snowflake", "bigquery", "databricks",
    ],
    "AI / ML": [
        "machine learning", "deep learning", "tensorflow", "pytorch", "keras",
        "scikit-learn", "pandas", "numpy", "nlp", "computer vision", "llm",
        "gpt", "bert", "transformers", "opencv", "langchain", "huggingface",
        "mlops", "data science", "statistical modeling", "neural networks",
    ],
    "Soft Skills": [
        "leadership", "communication", "teamwork", "collaboration", "agile",
        "scrum", "kanban", "project management", "mentoring", "problem solving",
        "critical thinking", "time management", "adaptability", "creativity",
    ],
    "Security": [
        "cybersecurity", "penetration testing", "owasp", "soc", "siem",
        "vulnerability", "cryptography", "zero trust", "iam", "oauth", "jwt",
        "ssl", "tls", "encryption",
    ],
}

# Flat map: phrase → category
PHRASE_TO_CAT: dict[str, str] = {}
for cat, skills in SKILL_CATEGORIES.items():
    for s in skills:
        PHRASE_TO_CAT[s.lower()] = cat

# Common English stop-words (fallback when NLTK not available)
BASIC_STOPWORDS = {
    "a", "an", "the", "and", "or", "but", "in", "on", "at", "to", "for",
    "of", "with", "by", "from", "as", "is", "was", "are", "were", "be",
    "been", "being", "have", "has", "had", "do", "does", "did", "will",
    "would", "could", "should", "may", "might", "shall", "can", "need",
    "that", "this", "these", "those", "it", "its", "we", "our", "you",
    "your", "they", "their", "he", "she", "his", "her", "i", "my",
    "also", "such", "any", "all", "more", "most", "some", "than", "then",
    "when", "where", "who", "which", "what", "how", "so", "if", "not",
    "no", "yes", "up", "out", "about", "into", "through", "over", "after",
    "before", "between", "other", "new", "work", "team", "strong",
    "experience", "working", "ability", "knowledge", "understanding",
    "looking", "seeking", "candidate", "role", "position", "years",
    "required", "preferred", "bonus", "including", "us", "join",
}


# ── Company Skills Database ───────────────────────────────────────────────────
# Maps company names to typical skills they hire for, industry, career page, etc.
COMPANY_DATABASE = {
    "Google": {
        "skills": ["python", "java", "c++", "go", "javascript", "typescript",
                   "machine learning", "deep learning", "tensorflow", "kubernetes",
                   "docker", "gcp", "cloud", "data science", "react", "angular",
                   "distributed systems", "algorithms", "linux", "sql", "rest",
                   "api", "microservices", "nlp", "computer vision", "ci/cd"],
        "industry": "Technology",
        "icon": "🔍",
        "color": "#4285F4",
        "careers_url": "https://careers.google.com",
        "description": "Search, cloud computing, AI, and advertising technology"
    },
    "Microsoft": {
        "skills": ["c#", "typescript", "javascript", "python", "java", "azure",
                   "docker", "kubernetes", ".net", "react", "sql", "machine learning",
                   "deep learning", "cloud", "devops", "ci/cd", "powershell",
                   "rest", "api", "graphql", "agile", "scrum", "microservices",
                   "linux", "tensorflow", "pytorch"],
        "industry": "Technology",
        "icon": "🪟",
        "color": "#00A4EF",
        "careers_url": "https://careers.microsoft.com",
        "description": "Cloud platforms, productivity software, AI, and enterprise solutions"
    },
    "Amazon / AWS": {
        "skills": ["python", "java", "javascript", "typescript", "aws", "docker",
                   "kubernetes", "terraform", "dynamodb", "react", "nodejs",
                   "microservices", "serverless", "lambda", "rest", "api",
                   "machine learning", "sql", "linux", "ci/cd", "devops",
                   "redis", "elasticsearch", "cloudformation"],
        "industry": "E-commerce / Cloud",
        "icon": "📦",
        "color": "#FF9900",
        "careers_url": "https://www.amazon.jobs",
        "description": "Cloud infrastructure, e-commerce, logistics, and AI services"
    },
    "Meta (Facebook)": {
        "skills": ["python", "javascript", "react", "typescript", "php", "c++",
                   "machine learning", "deep learning", "pytorch", "graphql",
                   "rest", "api", "sql", "nosql", "distributed systems",
                   "data science", "nlp", "computer vision", "docker", "linux"],
        "industry": "Social Media / VR",
        "icon": "🌐",
        "color": "#0668E1",
        "careers_url": "https://www.metacareers.com",
        "description": "Social platforms, virtual reality, and AI research"
    },
    "Apple": {
        "skills": ["swift", "python", "c++", "javascript", "machine learning",
                   "deep learning", "ios", "objective-c", "react", "sql",
                   "docker", "kubernetes", "ci/cd", "rest", "api", "linux",
                   "computer vision", "nlp", "data science"],
        "industry": "Consumer Electronics",
        "icon": "🍎",
        "color": "#A2AAAD",
        "careers_url": "https://jobs.apple.com",
        "description": "Hardware, software, and AI-powered consumer products"
    },
    "Netflix": {
        "skills": ["python", "java", "javascript", "react", "nodejs", "aws",
                   "docker", "kubernetes", "microservices", "machine learning",
                   "data science", "sql", "nosql", "cassandra", "elasticsearch",
                   "rest", "api", "ci/cd", "linux", "agile"],
        "industry": "Entertainment / Streaming",
        "icon": "🎬",
        "color": "#E50914",
        "careers_url": "https://jobs.netflix.com",
        "description": "Streaming platform with advanced recommendation systems"
    },
    "Spotify": {
        "skills": ["python", "java", "javascript", "typescript", "react",
                   "nodejs", "gcp", "docker", "kubernetes", "machine learning",
                   "data science", "sql", "nosql", "microservices", "rest",
                   "api", "agile", "ci/cd"],
        "industry": "Music / Entertainment",
        "icon": "🎵",
        "color": "#1DB954",
        "careers_url": "https://www.lifeatspotify.com",
        "description": "Music streaming, personalized playlists, and audio content"
    },
    "Salesforce": {
        "skills": ["java", "javascript", "python", "react", "typescript",
                   "sql", "rest", "api", "aws", "docker", "kubernetes",
                   "agile", "scrum", "ci/cd", "machine learning", "lightning",
                   "apex", "heroku", "microservices"],
        "industry": "Enterprise / CRM",
        "icon": "☁️",
        "color": "#00A1E0",
        "careers_url": "https://www.salesforce.com/company/careers",
        "description": "CRM platform, enterprise cloud, and business automation"
    },
    "Adobe": {
        "skills": ["javascript", "react", "python", "java", "c++", "typescript",
                   "machine learning", "deep learning", "computer vision",
                   "nodejs", "aws", "docker", "rest", "api", "sql",
                   "agile", "ci/cd", "css", "html"],
        "industry": "Creative Software",
        "icon": "🎨",
        "color": "#FF0000",
        "careers_url": "https://www.adobe.com/careers.html",
        "description": "Creative tools, digital media, and marketing technology"
    },
    "Uber": {
        "skills": ["python", "java", "go", "javascript", "react", "nodejs",
                   "machine learning", "data science", "sql", "nosql",
                   "docker", "kubernetes", "microservices", "aws", "gcp",
                   "rest", "api", "kafka", "redis", "ci/cd"],
        "industry": "Transportation / Delivery",
        "icon": "🚗",
        "color": "#000000",
        "careers_url": "https://www.uber.com/careers",
        "description": "Ride-sharing, delivery logistics, and autonomous driving"
    },
    "Twitter / X": {
        "skills": ["python", "java", "scala", "javascript", "react",
                   "machine learning", "data science", "sql", "nosql",
                   "docker", "kubernetes", "microservices", "aws", "gcp",
                   "rest", "api", "kafka", "redis", "graphql"],
        "industry": "Social Media",
        "icon": "𝕏",
        "color": "#1DA1F2",
        "careers_url": "https://careers.twitter.com",
        "description": "Real-time social platform and conversation network"
    },
    "Stripe": {
        "skills": ["ruby", "python", "java", "javascript", "typescript",
                   "react", "go", "rest", "api", "sql", "nosql",
                   "aws", "docker", "kubernetes", "microservices",
                   "ci/cd", "linux", "security", "cryptography"],
        "industry": "Fintech / Payments",
        "icon": "💳",
        "color": "#635BFF",
        "careers_url": "https://stripe.com/jobs",
        "description": "Online payment processing and financial infrastructure"
    },
    "Airbnb": {
        "skills": ["python", "java", "javascript", "react", "typescript",
                   "ruby", "rails", "machine learning", "data science",
                   "sql", "nosql", "aws", "docker", "kubernetes",
                   "rest", "api", "ci/cd", "agile"],
        "industry": "Travel / Hospitality",
        "icon": "🏠",
        "color": "#FF5A5F",
        "careers_url": "https://careers.airbnb.com",
        "description": "Travel marketplace, property management, and experiences"
    },
    "Shopify": {
        "skills": ["ruby", "rails", "javascript", "react", "typescript",
                   "python", "graphql", "rest", "api", "sql", "nosql",
                   "docker", "kubernetes", "aws", "gcp", "ci/cd",
                   "agile", "machine learning"],
        "industry": "E-commerce / SaaS",
        "icon": "🛍️",
        "color": "#96BF48",
        "careers_url": "https://www.shopify.com/careers",
        "description": "E-commerce platform powering online and retail stores"
    },
    "IBM": {
        "skills": ["python", "java", "javascript", "typescript", "go",
                   "machine learning", "deep learning", "nlp", "cloud",
                   "docker", "kubernetes", "terraform", "sql", "nosql",
                   "rest", "api", "devops", "ci/cd", "linux",
                   "cybersecurity", "blockchain"],
        "industry": "Enterprise Technology",
        "icon": "🖥️",
        "color": "#0530AD",
        "careers_url": "https://www.ibm.com/careers",
        "description": "Hybrid cloud, AI, consulting, and enterprise solutions"
    },
    "Oracle": {
        "skills": ["java", "python", "sql", "plsql", "javascript", "typescript",
                   "oracle", "cloud", "docker", "kubernetes", "rest", "api",
                   "machine learning", "linux", "ci/cd", "devops",
                   "microservices"],
        "industry": "Enterprise / Database",
        "icon": "🔴",
        "color": "#C74634",
        "careers_url": "https://www.oracle.com/careers",
        "description": "Cloud infrastructure, databases, and enterprise applications"
    },
    "Tesla": {
        "skills": ["python", "c++", "java", "machine learning", "deep learning",
                   "computer vision", "pytorch", "tensorflow", "linux",
                   "docker", "kubernetes", "ci/cd", "embedded", "ros",
                   "sql", "data science", "neural networks"],
        "industry": "Automotive / Energy",
        "icon": "⚡",
        "color": "#CC0000",
        "careers_url": "https://www.tesla.com/careers",
        "description": "Electric vehicles, autonomous driving, and clean energy"
    },
    "Databricks": {
        "skills": ["python", "scala", "java", "sql", "machine learning",
                   "deep learning", "data science", "databricks", "spark",
                   "aws", "azure", "gcp", "docker", "kubernetes",
                   "rest", "api", "mlops", "tensorflow", "pytorch"],
        "industry": "Data / AI",
        "icon": "🧱",
        "color": "#FF3621",
        "careers_url": "https://www.databricks.com/company/careers",
        "description": "Unified data analytics and AI platform built on Apache Spark"
    },
    "Nvidia": {
        "skills": ["c++", "python", "cuda", "deep learning", "machine learning",
                   "pytorch", "tensorflow", "computer vision", "nlp",
                   "gpu", "linux", "docker", "kubernetes", "ci/cd",
                   "neural networks", "data science"],
        "industry": "Semiconductors / AI",
        "icon": "🟢",
        "color": "#76B900",
        "careers_url": "https://www.nvidia.com/en-us/about-nvidia/careers",
        "description": "GPU computing, AI hardware, and autonomous machines"
    },
    "Deloitte": {
        "skills": ["python", "java", "javascript", "sql", "aws", "azure",
                   "gcp", "machine learning", "data science", "agile",
                   "scrum", "project management", "cybersecurity",
                   "devops", "ci/cd", "leadership", "communication",
                   "teamwork", "problem solving"],
        "industry": "Consulting / Professional Services",
        "icon": "📊",
        "color": "#86BC25",
        "careers_url": "https://www2.deloitte.com/careers",
        "description": "Technology consulting, audit, and advisory services"
    },
    "Accenture": {
        "skills": ["python", "java", "javascript", "sql", "aws", "azure",
                   "docker", "kubernetes", "agile", "scrum", "devops",
                   "ci/cd", "machine learning", "cloud", "microservices",
                   "project management", "leadership", "communication",
                   "teamwork"],
        "industry": "Consulting / IT Services",
        "icon": "🔷",
        "color": "#A100FF",
        "careers_url": "https://www.accenture.com/careers",
        "description": "Digital transformation, cloud, and technology consulting"
    },
    "Infosys": {
        "skills": ["python", "java", "javascript", "sql", "aws", "azure",
                   "docker", "kubernetes", "agile", "scrum", "devops",
                   "ci/cd", "machine learning", "rest", "api",
                   "project management", "communication", "teamwork"],
        "industry": "IT Services / Consulting",
        "icon": "🔵",
        "color": "#007CC3",
        "careers_url": "https://www.infosys.com/careers",
        "description": "IT outsourcing, consulting, and next-gen digital services"
    },
    "TCS (Tata Consultancy)": {
        "skills": ["python", "java", "javascript", "sql", "aws", "azure",
                   "docker", "kubernetes", "agile", "scrum", "devops",
                   "ci/cd", "machine learning", "rest", "api", "spring",
                   "project management", "communication"],
        "industry": "IT Services / Consulting",
        "icon": "🏢",
        "color": "#0066B3",
        "careers_url": "https://www.tcs.com/careers",
        "description": "Global IT services, consulting, and business solutions"
    },
    "Wipro": {
        "skills": ["python", "java", "javascript", "sql", "aws", "azure",
                   "docker", "kubernetes", "agile", "scrum", "devops",
                   "ci/cd", "cloud", "rest", "api", "spring",
                   "project management", "communication"],
        "industry": "IT Services",
        "icon": "🌸",
        "color": "#3A1078",
        "careers_url": "https://careers.wipro.com",
        "description": "IT services, consulting, and digital transformation"
    },
    "Coinbase": {
        "skills": ["python", "go", "javascript", "react", "typescript",
                   "ruby", "rails", "sql", "nosql", "aws", "docker",
                   "kubernetes", "rest", "api", "blockchain",
                   "cryptography", "security", "microservices", "ci/cd"],
        "industry": "Crypto / Fintech",
        "icon": "🪙",
        "color": "#0052FF",
        "careers_url": "https://www.coinbase.com/careers",
        "description": "Cryptocurrency exchange and blockchain platform"
    },
    "Twilio": {
        "skills": ["python", "java", "javascript", "typescript", "react",
                   "nodejs", "rest", "api", "aws", "docker",
                   "kubernetes", "sql", "nosql", "microservices",
                   "ci/cd", "agile", "communication"],
        "industry": "Cloud Communications",
        "icon": "📱",
        "color": "#F22F46",
        "careers_url": "https://www.twilio.com/company/jobs",
        "description": "Cloud communications APIs for messaging, voice, and video"
    },
    "Atlassian": {
        "skills": ["java", "python", "javascript", "typescript", "react",
                   "nodejs", "aws", "docker", "kubernetes", "sql",
                   "rest", "api", "agile", "scrum", "ci/cd",
                   "microservices", "teamwork", "collaboration"],
        "industry": "Productivity Software",
        "icon": "🔷",
        "color": "#0052CC",
        "careers_url": "https://www.atlassian.com/company/careers",
        "description": "Team collaboration tools (Jira, Confluence, Trello)"
    },
    "Palantir": {
        "skills": ["python", "java", "javascript", "typescript", "react",
                   "sql", "nosql", "machine learning", "data science",
                   "aws", "docker", "kubernetes", "rest", "api",
                   "linux", "distributed systems", "security"],
        "industry": "Data Analytics / Defense",
        "icon": "🛡️",
        "color": "#101113",
        "careers_url": "https://www.palantir.com/careers",
        "description": "Big data analytics for government and enterprise"
    },
    "Snowflake": {
        "skills": ["python", "java", "sql", "javascript", "typescript",
                   "snowflake", "aws", "azure", "gcp", "docker",
                   "kubernetes", "data science", "machine learning",
                   "rest", "api", "ci/cd", "spark"],
        "industry": "Cloud Data",
        "icon": "❄️",
        "color": "#29B5E8",
        "careers_url": "https://careers.snowflake.com",
        "description": "Cloud data platform for analytics and data warehousing"
    },
    "Figma": {
        "skills": ["javascript", "typescript", "react", "css", "html",
                   "nodejs", "rust", "c++", "webgl", "rest", "api",
                   "docker", "aws", "sql", "ci/cd", "agile"],
        "industry": "Design Tools",
        "icon": "🎨",
        "color": "#F24E1E",
        "careers_url": "https://www.figma.com/careers",
        "description": "Collaborative interface design and prototyping tool"
    },
}


def match_companies_to_resume(resume_keywords: list[str], top_n: int = 8) -> list[dict]:
    """
    Score every company in COMPANY_DATABASE against the resume's keywords.
    Returns the top_n best-matching companies with metadata.
    """
    resume_set = set(kw.lower() for kw in resume_keywords)
    results = []

    for company, info in COMPANY_DATABASE.items():
        company_skills = set(s.lower() for s in info["skills"])
        matched_skills = resume_set & company_skills

        if not matched_skills:
            continue

        match_pct = round(len(matched_skills) / len(company_skills) * 100)

        results.append({
            "company": company,
            "match_pct": match_pct,
            "matched_skills": sorted(matched_skills),
            "total_skills": len(company_skills),
            "matched_count": len(matched_skills),
            "industry": info["industry"],
            "icon": info["icon"],
            "color": info["color"],
            "careers_url": info["careers_url"],
            "description": info["description"],
        })

    results.sort(key=lambda x: (-x["match_pct"], -x["matched_count"]))
    return results[:top_n]


# ── NLP helpers ───────────────────────────────────────────────────────────────

def clean_text(text: str) -> str:
    """Lowercase and strip punctuation."""
    text = text.lower()
    text = re.sub(r"[^\w\s\-/+#.]", " ", text)
    return text


def tokenize(text: str) -> list[str]:
    """Tokenise text, returning meaningful tokens."""
    if NLTK_AVAILABLE:
        tokens = word_tokenize(clean_text(text))
    else:
        tokens = re.findall(r"\b[\w#\+\.]+\b", clean_text(text))
    stop = STOPWORDS if NLTK_AVAILABLE else BASIC_STOPWORDS
    result = []
    for tok in tokens:
        if len(tok) < 2:
            continue
        if tok in stop:
            continue
        if LEMMATIZER:
            tok = LEMMATIZER.lemmatize(tok)
        result.append(tok)
    return result


def extract_phrases(text: str) -> list[str]:
    """Extract known multi-word skill phrases from text."""
    lower = text.lower()
    found = []
    # longest phrases first to avoid sub-phrase double-counting
    sorted_phrases = sorted(PHRASE_TO_CAT.keys(), key=lambda p: -len(p))
    for phrase in sorted_phrases:
        if re.search(r"\b" + re.escape(phrase) + r"\b", lower):
            found.append(phrase)
    return found


def extract_keywords(text: str, top_n: int = 60) -> list[str]:
    """
    Combine phrase-level skill extraction with TF-style token frequency,
    returning a deduplicated ranked list of keywords.
    """
    phrases = extract_phrases(text)
    tokens = tokenize(text)

    # Remove tokens already covered by a phrase
    phrase_tokens: set[str] = set()
    for p in phrases:
        for w in p.split():
            phrase_tokens.add(w)

    freq = Counter(t for t in tokens if t not in phrase_tokens)
    # Filter out very generic words not in stopwords but not useful
    extra_noise = {"experience", "work", "team", "role", "company", "year",
                   "use", "like", "help", "make", "get", "used", "set", "well"}
    top_tokens = [w for w, _ in freq.most_common(top_n) if w not in extra_noise and len(w) > 2]

    # Merge, keeping phrases at the front
    seen = set(phrases)
    combined = list(phrases)
    for tok in top_tokens:
        if tok not in seen:
            combined.append(tok)
            seen.add(tok)
    return combined[:top_n]


def stem_simple(word: str) -> str:
    """Simple suffix-stripping stemmer (fallback)."""
    for suffix in ("ing", "tion", "ed", "er", "ly", "s"):
        if word.endswith(suffix) and len(word) - len(suffix) > 3:
            return word[: -len(suffix)]
    return word


def words_match(a: str, b: str) -> str:
    """Return 'full', 'partial', or 'none' similarity between two keywords."""
    a, b = a.lower(), b.lower()
    if a == b:
        return "full"
    # one is a substring of the other
    if a in b or b in a:
        return "partial"
    # stem both
    sa = stem_simple(a) if not LEMMATIZER else LEMMATIZER.lemmatize(a)
    sb = stem_simple(b) if not LEMMATIZER else LEMMATIZER.lemmatize(b)
    if sa == sb:
        return "full"
    if sa in sb or sb in sa:
        return "partial"
    return "none"


def compare_keywords(jd_kws: list[str], resume_kws: list[str]):
    """
    For each JD keyword decide: matched / partial / missing.
    Returns three lists and an ATS score (0-100).
    """
    resume_set = set(resume_kws)
    matched, partial, missing = [], [], []

    for kw in jd_kws:
        best = "none"
        for rw in resume_kws:
            m = words_match(kw, rw)
            if m == "full":
                best = "full"
                break
            if m == "partial":
                best = "partial"

        if best == "full":
            matched.append(kw)
        elif best == "partial":
            partial.append(kw)
        else:
            missing.append(kw)

    total = len(jd_kws) if jd_kws else 1
    score = round((len(matched) + 0.5 * len(partial)) / total * 100)
    return matched, partial, missing, score


def category_breakdown(matched: list[str], partial: list[str], missing: list[str]) -> list[dict]:
    """
    Return per-category match percentages for the result panel.
    Only include categories that appear in the JD keywords.
    """
    all_jd = matched + partial + missing
    cats: dict[str, dict] = {}
    for kw in all_jd:
        cat = PHRASE_TO_CAT.get(kw.lower(), "Other Skills")
        cats.setdefault(cat, {"total": 0, "matched": 0, "partial": 0})
        cats[cat]["total"] += 1
        if kw in matched:
            cats[cat]["matched"] += 1
        elif kw in partial:
            cats[cat]["partial"] += 1

    breakdown = []
    for cat, data in cats.items():
        if data["total"] == 0:
            continue
        pct = round((data["matched"] + 0.5 * data["partial"]) / data["total"] * 100)
        # pick a gradient color based on score
        if pct >= 75:
            color = "#22d3a7"
        elif pct >= 45:
            color = "#a78bfa"
        else:
            color = "#f4507a"
        breakdown.append({
            "name": cat,
            "pct": pct,
            "matched": data["matched"],
            "partial": data["partial"],
            "total": data["total"],
            "color": color,
        })
    breakdown.sort(key=lambda x: -x["pct"])
    return breakdown


def build_tips(matched: list[str], partial: list[str], missing: list[str], score: int) -> list[dict]:
    """Generate contextual improvement tips based on analysis results."""
    tips = []

    if score < 40:
        tips.append({
            "icon": "🚨",
            "text": f"Your ATS score is {score}%. Most ATS systems filter out resumes below 60%. Significant keyword alignment work is needed.",
        })
    elif score < 60:
        tips.append({
            "icon": "⚠️",
            "text": f"Your score of {score}% is borderline. Adding the missing keywords could push you into the top applicant pool.",
        })
    else:
        tips.append({
            "icon": "✅",
            "text": f"Good match at {score}%! Fine-tune by naturally incorporating the remaining missing terms.",
        })

    if missing:
        top_missing = missing[:5]
        tips.append({
            "icon": "🔑",
            "text": f"High-priority missing keywords: {', '.join(top_missing)}. Add these to your skills section or work experience.",
        })

    if partial:
        tips.append({
            "icon": "🔶",
            "text": f"Partially matched terms ({', '.join(partial[:4])}): Use the exact phrasing from the job description for best ATS results.",
        })

    if len(matched) > 0:
        tips.append({
            "icon": "💡",
            "text": "Use the exact keyword from the job description (not synonyms) — ATS parsers do literal string matching.",
        })

    tips.append({
        "icon": "📄",
        "text": "Include a dedicated 'Skills' or 'Technical Skills' section near the top. ATS systems weight skills sections heavily.",
    })
    tips.append({
        "icon": "🔢",
        "text": "Quantify your achievements where possible (e.g., 'Reduced load time by 40%'). It signals impact alongside the keywords.",
    })

    return tips


def ai_enhance_resume(resume: str, missing: list[str], partial: list[str], jd: str) -> str:
    """
    Rule-based AI resume enhancer — rewrites the resume to naturally
    weave in missing and partial-match keywords without external APIs.
    """
    lines = resume.strip().splitlines()
    output_lines = []

    # Section detection heuristics
    section_headers = {
        "skills": re.compile(r"\b(skill|competenc|technolog|proficienc|expertise)\b", re.I),
        "experience": re.compile(r"\b(experience|work|employment|job|career|history)\b", re.I),
        "summary": re.compile(r"\b(summary|profile|objective|about)\b", re.I),
    }

    skills_section_idx = None
    summary_section_idx = None
    for i, line in enumerate(lines):
        if section_headers["skills"].search(line) and len(line.strip()) < 40:
            skills_section_idx = i
        if section_headers["summary"].search(line) and len(line.strip()) < 40 and summary_section_idx is None:
            summary_section_idx = i

    # Build enhanced resume
    all_to_add = list(dict.fromkeys(missing + partial))  # dedup, preserving order
    skills_added = False

    for i, line in enumerate(lines):
        output_lines.append(line)

        # After skills section header, inject missing keywords
        if skills_section_idx is not None and i == skills_section_idx and not skills_added:
            output_lines.append(f"• {', '.join(all_to_add[:12])}")  # add up to 12
            skills_added = True

        # After summary section, note new technologies
        if summary_section_idx is not None and i == summary_section_idx + 1 and missing:
            first_line = line.strip()
            if first_line and not first_line.startswith("•"):
                # append keywords naturally to the first summary sentence
                addition = f" Experienced with {', '.join(missing[:3])}."
                output_lines[-1] = line.rstrip() + addition

    # If no skills section found, append one at the end
    if not skills_added and all_to_add:
        output_lines.append("")
        output_lines.append("ADDITIONAL SKILLS & KEYWORDS")
        output_lines.append("─" * 40)
        # Group by category
        by_cat: dict[str, list[str]] = {}
        uncategorised = []
        for kw in all_to_add:
            cat = PHRASE_TO_CAT.get(kw.lower())
            if cat:
                by_cat.setdefault(cat, []).append(kw)
            else:
                uncategorised.append(kw)
        for cat, kws in by_cat.items():
            output_lines.append(f"• {cat}: {', '.join(kws)}")
        if uncategorised:
            output_lines.append(f"• Other: {', '.join(uncategorised)}")

    return "\n".join(output_lines)


# ── File parsing ───────────────────────────────────────────────────────────────

def parse_pdf(file_bytes: bytes) -> str:
    if not PDF_SUPPORT:
        return ""
    with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as tmp:
        tmp.write(file_bytes)
        tmp_path = tmp.name
    try:
        text_parts = []
        with pdfplumber.open(tmp_path) as pdf:
            for page in pdf.pages:
                t = page.extract_text()
                if t:
                    text_parts.append(t)
        return "\n".join(text_parts)
    finally:
        os.unlink(tmp_path)


def parse_docx(file_bytes: bytes) -> str:
    if not DOCX_SUPPORT:
        return ""
    with tempfile.NamedTemporaryFile(suffix=".docx", delete=False) as tmp:
        tmp.write(file_bytes)
        tmp_path = tmp.name
    try:
        doc = DocxDocument(tmp_path)
        return "\n".join(p.text for p in doc.paragraphs if p.text.strip())
    finally:
        os.unlink(tmp_path)


# ── Routes ─────────────────────────────────────────────────────────────────────

@app.route("/")
def index():
    return app.send_static_file("index.html")


@app.route("/companies")
def companies_page():
    return app.send_static_file("companies.html")


# ── Auth Routes ────────────────────────────────────────────────────────────────

@app.route("/api/auth/register", methods=["POST"])
def register():
    """Register a new user account."""
    body = request.get_json(silent=True) or {}
    name = body.get("name", "").strip()
    email = body.get("email", "").strip().lower()
    password = body.get("password", "")

    if not name or len(name) < 2:
        return jsonify({"error": "Name must be at least 2 characters"}), 400
    if not email or "@" not in email:
        return jsonify({"error": "Valid email is required"}), 400
    if not password or len(password) < 6:
        return jsonify({"error": "Password must be at least 6 characters"}), 400

    conn = get_db()
    existing = conn.execute("SELECT id FROM users WHERE email = ?", (email,)).fetchone()
    if existing:
        conn.close()
        return jsonify({"error": "An account with this email already exists"}), 409

    user_id = str(uuid.uuid4())
    hashed = hash_password(password)
    color = AVATAR_COLORS[hash(email) % len(AVATAR_COLORS)]

    conn.execute(
        "INSERT INTO users (id, name, email, password, avatar_color) VALUES (?, ?, ?, ?, ?)",
        (user_id, name, email, hashed, color)
    )
    conn.commit()
    conn.close()

    token = create_session(user_id)

    return jsonify({
        "token": token,
        "user": {
            "id": user_id,
            "name": name,
            "email": email,
            "avatar_color": color,
        }
    }), 201


@app.route("/api/auth/login", methods=["POST"])
def login():
    """Login with email and password."""
    body = request.get_json(silent=True) or {}
    email = body.get("email", "").strip().lower()
    password = body.get("password", "")

    if not email or not password:
        return jsonify({"error": "Email and password are required"}), 400

    conn = get_db()
    user = conn.execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone()
    conn.close()

    if not user or not verify_password(password, user["password"]):
        return jsonify({"error": "Invalid email or password"}), 401

    token = create_session(user["id"])

    return jsonify({
        "token": token,
        "user": {
            "id": user["id"],
            "name": user["name"],
            "email": user["email"],
            "avatar_color": user["avatar_color"],
        }
    })


@app.route("/api/auth/me", methods=["GET"])
def get_me():
    """Get current user profile from token."""
    user = get_current_user()
    if not user:
        return jsonify({"error": "Not authenticated"}), 401
    return jsonify({
        "user": {
            "id": user["id"],
            "name": user["name"],
            "email": user["email"],
            "avatar_color": user["avatar_color"],
            "created_at": user["created_at"],
        }
    })


@app.route("/api/auth/logout", methods=["POST"])
def logout():
    """Logout — invalidate the current session token."""
    auth = request.headers.get('Authorization', '')
    if auth.startswith('Bearer '):
        token = auth[7:]
        conn = get_db()
        conn.execute("DELETE FROM sessions WHERE token = ?", (token,))
        conn.commit()
        conn.close()
    return jsonify({"message": "Logged out successfully"})


@app.route("/api/history", methods=["GET"])
def get_history():
    """Get analysis history for the current user."""
    user = get_current_user()
    if not user:
        return jsonify({"error": "Not authenticated"}), 401
    conn = get_db()
    rows = conn.execute(
        "SELECT * FROM analysis_history WHERE user_id = ? ORDER BY created_at DESC LIMIT 20",
        (user["id"],)
    ).fetchall()
    conn.close()
    return jsonify({"history": [dict(r) for r in rows]})


@app.route("/api/history", methods=["POST"])
def save_history():
    """Save an analysis result to history."""
    user = get_current_user()
    if not user:
        return jsonify({"error": "Not authenticated"}), 401
    body = request.get_json(silent=True) or {}
    entry_id = str(uuid.uuid4())
    conn = get_db()
    conn.execute(
        "INSERT INTO analysis_history (id, user_id, score, label, jd_preview, matched_count, missing_count) VALUES (?, ?, ?, ?, ?, ?, ?)",
        (
            entry_id,
            user["id"],
            body.get("score", 0),
            body.get("label", ""),
            (body.get("jd_preview", ""))[:200],
            body.get("matched_count", 0),
            body.get("missing_count", 0),
        )
    )
    conn.commit()
    conn.close()
    return jsonify({"saved": True, "id": entry_id}), 201


@app.route("/api/parse-file", methods=["POST"])
def parse_file():
    """Parse an uploaded PDF or DOCX and return its plain text."""
    if "file" not in request.files:
        return jsonify({"error": "No file provided"}), 400

    f = request.files["file"]
    filename = f.filename.lower()
    data = f.read()

    if filename.endswith(".pdf"):
        text = parse_pdf(data)
        if not text:
            return jsonify({"error": "PDF parsing not available. Install pdfplumber: pip install pdfplumber"}), 422
    elif filename.endswith(".docx"):
        text = parse_docx(data)
        if not text:
            return jsonify({"error": "DOCX parsing not available. Install python-docx: pip install python-docx"}), 422
    elif filename.endswith(".txt"):
        text = data.decode("utf-8", errors="replace")
    else:
        return jsonify({"error": "Unsupported file type. Use .txt, .pdf, or .docx"}), 415

    return jsonify({"text": text})


@app.route("/api/analyze", methods=["POST"])
def analyze():
    """
    Main analysis endpoint.
    Expects JSON: { "jd": "...", "resume": "..." }
    Returns:  score, matched/partial/missing keywords, category breakdown, tips.
    """
    body = request.get_json(silent=True) or {}
    jd_text = body.get("jd", "").strip()
    resume_text = body.get("resume", "").strip()

    if not jd_text:
        return jsonify({"error": "Job description is required"}), 400
    if not resume_text:
        return jsonify({"error": "Resume text is required"}), 400

    # Extract keywords
    jd_kws = extract_keywords(jd_text, top_n=50)
    resume_kws = extract_keywords(resume_text, top_n=80)

    # Compare
    matched, partial, missing, score = compare_keywords(jd_kws, resume_kws)

    # Score label
    if score >= 80:
        label = "Excellent"
    elif score >= 60:
        label = "Good"
    elif score >= 40:
        label = "Fair"
    else:
        label = "Poor"

    # Category breakdown
    breakdown = category_breakdown(matched, partial, missing)

    # Tips
    tips = build_tips(matched, partial, missing, score)

    # Company matches based on resume skills
    company_matches = match_companies_to_resume(resume_kws, top_n=10)

    return jsonify({
        "score": score,
        "label": label,
        "matched": matched,
        "partial": partial,
        "missing": missing,
        "jd_keywords": jd_kws,
        "resume_keywords": resume_kws,
        "category_breakdown": breakdown,
        "tips": tips,
        "company_matches": company_matches,
        "stats": {
            "jd_keyword_count": len(jd_kws),
            "resume_keyword_count": len(resume_kws),
            "matched_count": len(matched),
            "partial_count": len(partial),
            "missing_count": len(missing),
        }
    })


@app.route("/api/enhance", methods=["POST"])
def enhance():
    """
    AI resume enhancement endpoint.
    Expects JSON: { "resume": "...", "missing": [...], "partial": [...], "jd": "..." }
    Returns: { "enhanced": "..." }
    """
    body = request.get_json(silent=True) or {}
    resume = body.get("resume", "").strip()
    missing = body.get("missing", [])
    partial = body.get("partial", [])
    jd = body.get("jd", "")

    if not resume:
        return jsonify({"error": "Resume text is required"}), 400
    if not missing and not partial:
        return jsonify({"enhanced": resume, "message": "Your resume already matches all keywords!"})

    enhanced = ai_enhance_resume(resume, missing, partial, jd)
    return jsonify({"enhanced": enhanced})


@app.route("/api/match-companies", methods=["POST"])
def match_companies():
    """
    Company matching endpoint.
    Expects JSON: { "resume": "..." }
    Returns: { "companies": [...] }
    """
    body = request.get_json(silent=True) or {}
    resume_text = body.get("resume", "").strip()

    if not resume_text:
        return jsonify({"error": "Resume text is required"}), 400

    resume_kws = extract_keywords(resume_text, top_n=80)
    companies = match_companies_to_resume(resume_kws, top_n=10)

    return jsonify({"companies": companies, "resume_keywords_used": resume_kws})


@app.route("/api/status", methods=["GET"])
def status():
    """Health check — also reports which optional libraries are available."""
    return jsonify({
        "status": "ok",
        "capabilities": {
            "pdf_parsing": PDF_SUPPORT,
            "docx_parsing": DOCX_SUPPORT,
            "nltk_nlp": NLTK_AVAILABLE,
        },
        "version": "1.0.0"
    })


# ── Entry point ────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    ok  = "[OK]"
    err = "[MISSING]"
    print("\nResumeAI Python Backend starting...")
    print(f"   PDF support  : {ok if PDF_SUPPORT  else err + ' pip install pdfplumber'}")
    print(f"   DOCX support : {ok if DOCX_SUPPORT else err + ' pip install python-docx'}")
    print(f"   NLTK NLP     : {ok if NLTK_AVAILABLE else err + ' pip install nltk'}")
    print("\n   Open http://localhost:5000 in your browser\n")
    app.run(debug=True, port=5000)
