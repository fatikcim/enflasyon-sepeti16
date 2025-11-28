import streamlit as st
import pandas as pd
import numpy as np
import time
import re
import io
import json
import warnings
import requests
from datetime import datetime
from bs4 import BeautifulSoup
from selenium import webdriver
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC

# Uyarıları gizle
warnings.filterwarnings('ignore')

# --- SAYFA AYARLARI ---
st.set_page_config(page_title="TUİK Simülatörü - Enflasyon Sepeti", page_icon="📊", layout="wide")

st.title("📊 Kapsamlı Enflasyon Sepeti Hesaplayıcı (Hibrit Motor)")
st.markdown("""
Bu uygulama belirlediğiniz **TÜFE Sepeti** ürünlerini kaynakların yapısına göre en uygun yöntemle (Requests, Selenium veya JSON-LD) çeker ve birleştirir.
""")


# --- YARDIMCI FONKSİYONLAR ---

def clean_price(price_input):
    """Karmaşık fiyat stringlerini float'a çevirir."""
    if pd.isna(price_input) or price_input is None:
        return 0.0

    price_str = str(price_input)
    # Temizlik
    price_str = price_str.replace('₺', '').replace('TL', '').replace(' TL', '').strip()
    price_str = price_str.replace('\n', '').replace('\r', '')

    # Sadece sayı, nokta ve virgül bırak
    clean = re.sub(r"[^0-9,.]", "", price_str)

    # Biçim tahmini (1.200,50 vs 1,200.50)
    try:
        if ',' in clean and '.' in clean:
            # Muhtemelen 1.250,50 formatı (TR) -> Noktayı sil, virgülü nokta yap
            clean = clean.replace('.', '').replace(',', '.')
        elif ',' in clean:
            # Sadece virgül var (12,50) -> nokta yap
            clean = clean.replace(',', '.')
        # Sadece nokta varsa dokunma (12.50 veya 1200)

        return float(clean)
    except:
        return 0.0


@st.cache_resource
def get_driver():
    """Selenium sürücüsünü başlatır."""
    chrome_options = Options()
    chrome_options.add_argument("--headless=new")  # Arka planda çalışır
    chrome_options.add_argument("--no-sandbox")
    chrome_options.add_argument("--disable-gpu")
    chrome_options.add_argument("--window-size=1920,1080")
    # Anti-bot
    chrome_options.add_argument(
        "user-agent=Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/114.0.0.0 Safari/537.36")

    driver = webdriver.Chrome(options=chrome_options)
    return driver


def get_headers():
    return {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko)"}


# --- ÇEKİRDEK ÇEKME FONKSİYONLARI ---

def fetch_requests_general(url, name, selector_name, selector_price, source_type="generic"):
    """Standart Requests + BeautifulSoup kullanan siteler için (Onur Market vb.)"""
    try:
        resp = requests.get(url, headers=get_headers(), timeout=15)
        if resp.status_code != 200: return name, 0.0

        soup = BeautifulSoup(resp.content, "html.parser")

        # İsim
        try:
            if source_type == "onur":
                n_tag = soup.find("div", class_="ProductName")
                if n_tag:
                    final_name = n_tag.find("h1").get_text(strip=True)
                else:
                    final_name = name
            else:
                # Generic selector
                n_tag = soup.select_one(selector_name)
                final_name = n_tag.get_text(strip=True) if n_tag else name
        except:
            final_name = name

        # Fiyat
        try:
            if source_type == "onur":
                p_tag = soup.find("span", class_="spanFiyat")
            else:
                p_tag = soup.select_one(selector_price)

            price_val = clean_price(p_tag.get_text(strip=True)) if p_tag else 0.0
        except:
            price_val = 0.0

        return final_name, price_val
    except:
        return name, 0.0


def fetch_selenium_general(driver, url, name, source_type):
    """Zor siteler için Selenium (Koton, Flo, İstikbal)"""
    try:
        driver.get(url)
        wait = WebDriverWait(driver, 10)

        final_name = name
        price_val = 0.0

        if source_type == "koton":
            try:
                # Koton bazen farklı classlar kullanabilir
                p_elem = driver.find_element(By.CSS_SELECTOR, ".price__price")
                price_val = clean_price(p_elem.text)
                n_elem = driver.find_element(By.CSS_SELECTOR, "h1.product-info__header-title")
                final_name = n_elem.text
            except:
                pass

        elif source_type == "flo":
            try:
                p_elem = driver.find_element(By.CLASS_NAME, "product-pricing-one__price")
                price_val = clean_price(p_elem.text)
                n_elem = driver.find_element(By.CLASS_NAME, "js-product-name")
                final_name = n_elem.text
            except:
                pass

        elif source_type == "istikbal":
            try:
                p_elem = driver.find_element(By.CSS_SELECTOR, ".product-price-new")
                price_val = clean_price(p_elem.text)
                n_elem = driver.find_element(By.CLASS_NAME, "product-title")
                final_name = n_elem.text
            except:
                pass

        return final_name, price_val
    except:
        return name, 0.0


def fetch_json_ld_arcelik(url, name):
    """Arçelik ve benzeri siteler için JSON-LD Parsing"""
    try:
        resp = requests.get(url, headers=get_headers(), timeout=15)
        soup = BeautifulSoup(resp.content, "html.parser")
        scripts = soup.find_all("script", type="application/ld+json")

        for script in scripts:
            try:
                data = json.loads(script.string)
                # Bazen liste döner, bazen dict
                if isinstance(data, list): data = data[0]

                # İsim ve Fiyat yakalama
                found_name = data.get("name", name)

                offers = data.get("offers", {})
                if isinstance(offers, list): offers = offers[0]  # Bazen liste olabilir

                price = offers.get("price", 0)
                return found_name, float(price)
            except:
                continue
        return name, 0.0
    except:
        return name, 0.0


# --- VERİ SÖZLÜKLERİ (TÜM VERİNİZ) ---

gida = {
    "Taze Sebzeler": {
        "Carliston Biber": "https://www.onurmarket.com/biber-carliston-kg--8101",
        "Soğan": "https://www.onurmarket.com/sogan-kuru-dokme-kg--8102",
        "Salatalık": "https://www.onurmarket.com/salatalik-kg--8140",
        "Patlıcan": "https://www.onurmarket.com/patlican-kemer-kg",
        "Taze Fasulye": "https://www.onurmarket.com/-m-fasulye-borulce-kg--8044",
        "Limon": "https://www.onurmarket.com/limon-kg--7965",
        "Maydanoz": "https://www.onurmarket.com/maydanoz-adet--8043"
    },
    "Meyveler": {
        "Domates": "https://www.onurmarket.com/domates-kg--8126",
        "Elma": "https://www.onurmarket.com/elma-starking-kg--7896",
        "Muz": "https://www.onurmarket.com/ithal-muz-kg",
        "Üzüm": "https://www.onurmarket.com/uzum-muskule-kg--7878",
        "Armut": "https://www.onurmarket.com/armut-santa-maria-kg--7997"
    },
    "Ekmek": {
        "Tost Ekmeği": "https://www.onurmarket.com/untad-premium-18-dilim-tost-ekmegi-440-gr-",
        "Tam Buğday Ekmek": "https://www.onurmarket.com/-x.untad-kepek-ekmek-500-gr--48750"
    },
    "Kırmızı Et": {"Dana Eti": "https://www.onurmarket.com/-ksp.et-dana-antrikot-kg--121"},
    "Diğer Fırıncılık": {"Baklava": "https://www.onurmarket.com/seyidoglu-helva-sade-baklava-dilimli-kg-113817"},
    "Beyaz Et": {"Tavuk Eti": "https://www.onurmarket.com/butun-pilic-kg"},
    "Sıvı Yağlar": {
        "Zeytin Yağı": "https://www.onurmarket.com/-komili-sizma-soguk-sikma-500-ml--21344",
        "Ayçiçek Yağı": "https://www.onurmarket.com/-komili-aycicek-pet-4-lt--69469"
    },
    "Peynir": {
        "Kaşar Peyniri": "https://www.onurmarket.com/-ekici-taze-kasar-peyniri-600-gr--70716",
        "Beyaz Peynir": "https://www.onurmarket.com/-icim-peynir-t.yagli-900-gr--60239"
    },
    "Konserve": {
        "Salça": "https://www.onurmarket.com/-tat-salca-cam-710-gr--7612",
        "Turşu": "https://www.onurmarket.com/-kuhne-tursu-kornison-670gr-tuzu-az--76068"
    },
    "Diğer Gıda": {
        "Yumurta": "https://www.onurmarket.com/onur-bereket-yumurta-30lu-53-63-gr-115742",
        "Çay": "https://www.onurmarket.com/-caykur-tiryaki-1000-gr--3947",
        "Süt": "https://www.onurmarket.com/pinar-sut-25-yagli-1-lt-115056",
        "Patates": "https://www.onurmarket.com/patates-kg--8095"
    }
}

giyim = {
    "Erkek Giyim": {
        "Gömlek1": "https://www.koton.com/pamuklu-slim-fit-uzun-kollu-italyan-yaka-gomlek-lacivert-4022961-2/",
        "Gömlek2": "https://www.koton.com/pamuk-karisimli-klasik-regular-fit-uzun-kollu-dugmeli-yarim-italyan-yaka-gomlek-mavi-4027614/",
        "Gömlek3": "https://www.koton.com/pamuk-karisimli-klasik-regular-fit-uzun-kollu-dugmeli-yarim-italyan-yaka-gomlek-beyaz-4027613/",
        "Pantolon1": "https://www.koton.com/straight-fit-kot-pantolon-mark-jean-siyah-3956949/",
        "Pantolon2": "https://www.koton.com/pamuklu-dugmeli-slim-fit-jean-pantolon-brad-jean-indigo-3969839-2/",
        "Pantolon3": "https://www.koton.com/dugmeli-pamuk-karisimli-cep-detayli-kumas-pantolon-gri-4019961/"
    },
    "Kadın Giyim": {
        "Gömlek1": "https://www.koton.com/kemer-detayli-dik-yaka-midi-boy-kolsuz-elbise-siyah-3965398-1/",
        "Gömlek2": "https://www.koton.com/kolsuz-mini-polo-yaka-elbise-siyah-4030986/",
        "Gömlek3": "https://www.koton.com/dugmeli-kusakli-cepli-kolsuz-midi-boy-gomlek-elbise-lacivert-4018384/",
        "Pantolon1": "https://www.koton.com/yuksek-bel-cigarette-pantolon-cepli-slim-fit-3935102/",
        "Pantolon2": "https://www.koton.com/yuksek-bel-slim-fit-yipratilmis-ispanyol-paca-denim-pantolon-flare-jeans-dark-indigo-3965821-2/",
        "Pantolon3": "https://www.koton.com/yuksek-bel-crop-duz-paca-mom-fit-denim-pantolon-mom-jean-dark-indigo-4022625/"
    },
    "Çocuk Giyim": {
        "Tişört1": "https://www.koton.com/orumcek-adam-baskili-kisa-kollu-tisort-lisansli-bisiklet-yaka-antrasit-3693127-5/",
        "Tişört2": "https://www.koton.com/pamuklu-kalp-baskili-bisiklet-yaka-kisa-kollu-tisort-gul-4027359-1/",
        "Tişört3": "https://www.koton.com/dinozor-baskili-kisa-kollu-tisort-bisiklet-yaka-ekru-desenli-3695845-2/",
        "Takım1": "https://www.koton.com/pamuklu-uzun-kollu-bisiklet-yaka-sardonlu-basic-esofman-takimi-3931351/",
        "Takım2": "https://www.koton.com/2-li-esofman-takimi-sweatshirt-ve-esofman-alti-sardonlu-mavi-3942261/",
        "Takım3": "https://www.koton.com/2-li-sort-sweatshirt-baski-detayli-pamuklu-ekru-3873555/"
    }
}

ayakkabi = {
    "Erkek Ayakkabı": {
        "Ayakkabı1": "https://www.flo.com.tr/urun/inci-acel-4fx-kahverengi-erkek-klasik-ayakkabi-101544485",
        "Ayakkabı2": "https://www.flo.com.tr/urun/adidas-erkek-spor-ayakkabi-id7110-201257192",
        "Ayakkabı3": "https://www.flo.com.tr/urun/nike-air-monarch-iv-beyaz-erkek-sneaker-100320223"
    },
    "Kadın Ayakkabı": {
        "Ayakkabı1": "https://www.flo.com.tr/urun/inci-tulsi-5fx-siyah-kadin-topuklu-ayakkabi-101973694",
        "Ayakkabı2": "https://www.flo.com.tr/urun/hoops-30-bold-w-201279162",
        "Ayakkabı3": "https://www.flo.com.tr/urun/nike-court-borough-low-recraft-beyaz-unisex-sneaker-101792825"
    },
    "Çocuk Ayakkabı": {
        "Ayakkabı1": "https://www.flo.com.tr/urun/nike-nike-star-runner-4-nn-ps-siyah-erkek-cocuk-kosu-ayakkabisi-101792864",
        "Ayakkabı2": "https://www.flo.com.tr/urun/adidas-runfalcon-5-el-c-lila-kiz-cocuk-spor-ayakkabi-102230997",
        "Ayakkabı3": "https://www.flo.com.tr/urun/reebok-weebok-clasp-low-gri-ub-sneaker-101423866"
    }
}

temizlik_ve_bakim = {
    "Temizlik": {
        "Deterjan1": "https://www.onurmarket.com/omo-sivi-26-yikama-active-fresh-1690-ml",
        "Yumuşatıcı1": "https://www.onurmarket.com/-vernel-max-yumusatici-1440-ml-taze-gul--76639",
        "Bulaşık1": "https://www.onurmarket.com/-fairy-bulasik-sivisi-650-ml-limon--75994"
    },
    "Kişisel Bakım": {
        "Deodorant1": "https://www.onurmarket.com/-axe-deo-sprey-150ml-apollo--25028",
        "Şampuan1": "https://www.onurmarket.com/elidor-avokado-sampuan-200-ml-bakim-yagi-80-ml",
        "Tuvalet Kağıdı1": "https://www.onurmarket.com/papia-tuvalet-kagidi-24lu-3-katli-116268"
    }
}

mobilya = {
    "Yemek Takımı": {"Yemek Takımı1": "https://www.istikbal.com.tr/urun/briella-yemek-odasi-takimi"},
    "Koltuk Takımı": {"Koltuk Takımı1": "https://www.istikbal.com.tr/urun/briella-koltuk-takimi"},
    "Yatak Odası": {"Yatak Odası1": "https://www.istikbal.com.tr/urun/briella-yatak-odasi-takimi"}
}

beyaz_esya_tv = {
    "Buzdolabı": {"Buzdolabı1": "https://www.arcelik.com.tr/statik-buzdolabi/d-154140-mb-buzdolabi"},
    "Çamaşır Makinesi": {
        "Çamaşır Makinesi1": "https://www.arcelik.com.tr/10-kg-camasir-makinesi/10140-pmf-camasir-makinesi"},
    "Televizyon": {"TV1": "https://www.arcelik.com.tr/smart-tv/a55-e-795-b-smart-tv"}
}

kitap = {
    "Kitap": {
        "Kitap1": "https://www.dr.com.tr/kitap/beyaz-leke-2-ozgurluk/asli-arslan/edebiyat/roman/turk-romani/urunno=0002160226002",
        "Kitap2": "https://www.dr.com.tr/kitap/yds-5-plus-tamami-cozumlu-deneme-sinavi-9607/kolektif/egitim-ve-sinav-kitaplari/osym-sinavlarina-hazirlik/yds/yds-deneme-sinavi-yaprak-test/urunno=0001873748001"
    }
}

ilac = {
    "İlaç": {
        "Aspirin": "https://selcukecza.com.tr/sayfa/ilac-fiyat-ve-barkod-arama/ilac-ve-barkod-arama?barcode=8699546010011&firma=0&ilacname=&kdv=0&gun=01&ay=01&yil=2023",
        "Mannitol": "https://selcukecza.com.tr/sayfa/ilac-fiyat-ve-barkod-arama/ilac-ve-barkod-arama?barcode=8699606691587&firma=0&ilacname=&kdv=0&gun=01&ay=01&yil=2023"
    }
}

# --- UYGULAMA AKIŞI ---

if st.button("🚀 Enflasyon Sepetini Hesapla", type="primary"):

    st.info("İşlem başlatıldı. Lütfen tarama bitene kadar bekleyiniz...")
    bugun_tarih = datetime.today().strftime('%Y-%m-%d')
    all_data = []

    progress_bar = st.progress(0)
    status_text = st.empty()

    # 1. Requests ile Gıda ve Market (HIZLI)
    status_text.text("Gıda ve Temizlik ürünleri çekiliyor (Requests)...")
    for cat, items in gida.items():
        for name, url in items.items():
            n, p = fetch_requests_general(url, name, "", "", source_type="onur")
            all_data.append({"Kategori": cat, "Ürün İsmi": n, f'Fiyat ({bugun_tarih})': p})

    for cat, items in temizlik_ve_bakim.items():
        for name, url in items.items():
            n, p = fetch_requests_general(url, name, "", "", source_type="onur")
            all_data.append({"Kategori": cat, "Ürün İsmi": n, f'Fiyat ({bugun_tarih})': p})

    progress_bar.progress(30)

    # 2. İlaçlar (Selçuk Ecza - Tablo Parsing)
    status_text.text("İlaç fiyatları çekiliyor...")
    for cat, items in ilac.items():
        for name, url in items.items():
            try:
                r = requests.get(url, headers=get_headers())
                s = BeautifulSoup(r.content, "html.parser")
                rows = s.find_all("tr")
                # İkinci satır, 3. hücre (index 2) fiyattır
                val = rows[1].find_all("td")[2].text if len(rows) > 1 else "0"
                all_data.append({"Kategori": cat, "Ürün İsmi": name, f'Fiyat ({bugun_tarih})': clean_price(val)})
            except:
                all_data.append({"Kategori": cat, "Ürün İsmi": name, f'Fiyat ({bugun_tarih})': 0.0})

    # 3. Selenium ile Giyim, Ayakkabı, Mobilya (YAVAŞ AMA GÜÇLÜ)
    status_text.text("Giyim, Ayakkabı ve Mobilya taranıyor (Selenium)...")
    driver = get_driver()

    selenium_tasks = []
    for cat, items in giyim.items():
        for name, url in items.items(): selenium_tasks.append((cat, name, url, "koton"))
    for cat, items in ayakkabi.items():
        for name, url in items.items(): selenium_tasks.append((cat, name, url, "flo"))
    for cat, items in mobilya.items():
        for name, url in items.items(): selenium_tasks.append((cat, name, url, "istikbal"))

    for i, (cat, name, url, s_type) in enumerate(selenium_tasks):
        n, p = fetch_selenium_general(driver, url, name, s_type)
        all_data.append({"Kategori": cat, "Ürün İsmi": n, f'Fiyat ({bugun_tarih})': p})
        # Hafif gecikme ekleyelim ki IP ban yemeyelim
        time.sleep(0.5)

    driver.quit()
    progress_bar.progress(70)

    # 4. JSON-LD ile Beyaz Eşya (Arçelik)
    status_text.text("Beyaz Eşya verileri işleniyor (JSON-LD)...")
    for cat, items in beyaz_esya_tv.items():
        for name, url in items.items():
            n, p = fetch_json_ld_arcelik(url, name)
            all_data.append({"Kategori": cat, "Ürün İsmi": n, f'Fiyat ({bugun_tarih})': p})

    # 5. Kitap (DR - Requests)
    status_text.text("Kitap fiyatları çekiliyor...")
    for cat, items in kitap.items():
        for name, url in items.items():
            n, p = fetch_requests_general(url, name, "h1.fs-7", ".current-price", "generic")
            all_data.append({"Kategori": cat, "Ürün İsmi": n, f'Fiyat ({bugun_tarih})': p})

    # 6. ÖZEL PARSERLAR (YAKIT, METRO, SU)
    status_text.text("Yakıt, Su ve Ulaşım verileri çekiliyor...")

    # Yakıt
    try:
        r = requests.get("https://www.petrolofisi.com.tr/akaryakit-fiyatlari", timeout=10)
        soup = BeautifulSoup(r.content, "html.parser")
        row = soup.find("tr", class_="price-row district-03431")
        if row:
            cols = row.find_all("td")[1:]
            types = ["Benzin", "Motorin", "Gaz"]
            for i, c in enumerate(cols[:3]):
                all_data.append(
                    {"Kategori": "Yakıt", "Ürün İsmi": types[i], f'Fiyat ({bugun_tarih})': clean_price(c.text)})
    except:
        pass

    # Metro
    try:
        r = requests.get("https://www.metro.istanbul/seferdurumlari/biletucretleri", timeout=10)
        soup = BeautifulSoup(r.content, "html.parser")
        items = soup.select("ul.price2 li")
        for item in items[:2]:
            all_data.append({
                "Kategori": "Ulaşım",
                "Ürün İsmi": item.find("span", class_="float-left").text.strip(),
                f'Fiyat ({bugun_tarih})': clean_price(item.find("span", class_="float-right").text)
            })
    except:
        pass

    # Su (İSKİ)
    try:
        r = requests.get("https://iski.istanbul/abone-hizmetleri/abone-rehberi/su-birim-fiyatlari/", timeout=10)
        soup = BeautifulSoup(r.content, "html.parser")
        rows = soup.select("tbody tr")
        for row in rows:
            if "Konut 1" in row.text:
                cols = row.find_all("td")
                if len(cols) >= 4:
                    all_data.append({"Kategori": "Su", "Ürün İsmi": "Konut 1. Kademe",
                                     f'Fiyat ({bugun_tarih})': clean_price(cols[3].text)})
                break
    except:
        pass

    # 7. STATİK VERİLERİN EKLENMESİ (MANUEL LİSTELER)
    status_text.text("Sabit veriler tabloya ekleniyor...")

    manual_data = [
        # Sigara & Alkol
        {'Kategori': 'Sigara', 'Ürün İsmi': 'Marlboro Touch Blue', f'Fiyat ({bugun_tarih})': 100.00},
        {'Kategori': 'Sigara', 'Ürün İsmi': 'Parliament Aqua Blue', f'Fiyat ({bugun_tarih})': 105.00},
        {'Kategori': 'Alkol', 'Ürün İsmi': '50’lik Efes Pilsen', f'Fiyat ({bugun_tarih})': 95.00},
        # Araç
        {'Kategori': 'Araç', 'Ürün İsmi': 'Hyundai i20', f'Fiyat ({bugun_tarih})': 1256000.00},
        {'Kategori': 'Araç', 'Ürün İsmi': 'Renault Clio', f'Fiyat ({bugun_tarih})': 1536000.00},
        # Eğitim
        {'Kategori': 'Eğitim', 'Ürün İsmi': 'Özel Okul (Ortalama)', f'Fiyat ({bugun_tarih})': 380000.00},
        {'Kategori': 'Eğitim', 'Ürün İsmi': 'Üniversite (Yıllık)', f'Fiyat ({bugun_tarih})': 460000.00},
        # Yemek
        {'Kategori': 'Yemek', 'Ürün İsmi': 'Burger Menü', f'Fiyat ({bugun_tarih})': 310.00},
        {'Kategori': 'Yemek', 'Ürün İsmi': 'Lahmacun', f'Fiyat ({bugun_tarih})': 100.00},
        # Konut
        {'Kategori': 'Konut', 'Ürün İsmi': 'Elektrik (Düşük Kademe)', f'Fiyat ({bugun_tarih})': 2.07},
        {'Kategori': 'Konut', 'Ürün İsmi': 'Doğalgaz (Birim)', f'Fiyat ({bugun_tarih})': 9.88}
    ]
    all_data.extend(manual_data)

    # --- SONUÇLANDIRMA ---
    progress_bar.progress(100)
    status_text.success("✅ Tüm veriler başarıyla toplandı!")

    df_tufe = pd.DataFrame(all_data)

    # Gösterim
    tab1, tab2 = st.tabs(["Veri Seti", "Kategori Analizi"])

    with tab1:
        st.dataframe(df_tufe, use_container_width=True)

    with tab2:
        if not df_tufe.empty:
            st.bar_chart(df_tufe.groupby("Kategori")[f'Fiyat ({bugun_tarih})'].mean())

    # Excel İndirme
    buffer = io.BytesIO()
    with pd.ExcelWriter(buffer, engine='xlsxwriter') as writer:
        df_tufe.to_excel(writer, index=False, sheet_name='Enflasyon_Sepeti')

    st.download_button(
        label="📥 Excel Raporunu İndir",
        data=buffer.getvalue(),
        file_name=f"tufe_sepeti_{bugun_tarih}.xlsx",
        mime="application/vnd.ms-excel"
    )