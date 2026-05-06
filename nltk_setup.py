"""Run once on first deploy to download NLTK data to a writable location."""
import nltk
import os

# Use a local directory so it works on read-only cloud filesystems
nltk_data_dir = os.path.join(os.path.dirname(__file__), "nltk_data")
os.makedirs(nltk_data_dir, exist_ok=True)
nltk.data.path.insert(0, nltk_data_dir)

packages = ["punkt_tab", "punkt", "stopwords", "wordnet",
            "averaged_perceptron_tagger_eng", "averaged_perceptron_tagger"]
for pkg in packages:
    nltk.download(pkg, download_dir=nltk_data_dir, quiet=True)

print("NLTK data downloaded.")
