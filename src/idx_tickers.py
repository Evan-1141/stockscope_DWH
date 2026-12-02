"""
StockScope IDX Master Ticker Directory
Curated reference of major Indonesia Stock Exchange (BEI) issuers
for quick search by ticker code or company name inside the dashboard.
"""

from typing import Dict, List

IDX_MASTER_TICKERS: List[Dict[str, str]] = [
    {"ticker": "AADI", "company_name": "PT Adaro Andalan Indonesia Tbk", "sector": "Energy"},
    {"ticker": "AALI", "company_name": "PT Astra Agro Lestari Tbk", "sector": "Consumer Non-Cyclicals"},
    {"ticker": "ACES", "company_name": "PT Aspirasi Hidup Indonesia Tbk", "sector": "Consumer Cyclicals"},
    {"ticker": "ADHI", "company_name": "PT Adhi Karya (Persero) Tbk", "sector": "Infrastructures"},
    {"ticker": "ADMR", "company_name": "PT Adaro Minerals Indonesia Tbk", "sector": "Basic Materials"},
    {"ticker": "ADRO", "company_name": "PT Alamtri Resources Indonesia Tbk", "sector": "Energy"},
    {"ticker": "AKRA", "company_name": "PT AKR Corporindo Tbk", "sector": "Energy"},
    {"ticker": "AMMN", "company_name": "PT Amman Mineral Internasional Tbk", "sector": "Basic Materials"},
    {"ticker": "AMRT", "company_name": "PT Sumber Alfaria Trijaya Tbk", "sector": "Consumer Non-Cyclicals"},
    {"ticker": "ANTM", "company_name": "PT Aneka Tambang Tbk", "sector": "Basic Materials"},
    {"ticker": "ARTO", "company_name": "PT Bank Jago Tbk", "sector": "Financials"},
    {"ticker": "ASII", "company_name": "PT Astra International Tbk", "sector": "Industrials"},
    {"ticker": "AUTO", "company_name": "PT Astra Otoparts Tbk", "sector": "Consumer Cyclicals"},
    {"ticker": "BBCA", "company_name": "PT Bank Central Asia Tbk", "sector": "Financials"},
    {"ticker": "BBNI", "company_name": "PT Bank Negara Indonesia (Persero) Tbk", "sector": "Financials"},
    {"ticker": "BBRI", "company_name": "PT Bank Rakyat Indonesia (Persero) Tbk", "sector": "Financials"},
    {"ticker": "BBTN", "company_name": "PT Bank Tabungan Negara (Persero) Tbk", "sector": "Financials"},
    {"ticker": "BDMN", "company_name": "PT Bank Danamon Indonesia Tbk", "sector": "Financials"},
    {"ticker": "BFIN", "company_name": "PT BFI Finance Indonesia Tbk", "sector": "Financials"},
    {"ticker": "BMRI", "company_name": "PT Bank Mandiri (Persero) Tbk", "sector": "Financials"},
    {"ticker": "BMTR", "company_name": "PT Global Mediacom Tbk", "sector": "Consumer Cyclicals"},
    {"ticker": "BREN", "company_name": "PT Barito Renewables Energy Tbk", "sector": "Infrastructures"},
    {"ticker": "BRIS", "company_name": "PT Bank Syariah Indonesia Tbk", "sector": "Financials"},
    {"ticker": "BRMS", "company_name": "PT Bumi Resources Minerals Tbk", "sector": "Basic Materials"},
    {"ticker": "BRPT", "company_name": "PT Barito Pacific Tbk", "sector": "Basic Materials"},
    {"ticker": "BSDE", "company_name": "PT Bumi Serpong Damai Tbk", "sector": "Properties & Real Estate"},
    {"ticker": "BTPS", "company_name": "PT Bank BTPN Syariah Tbk", "sector": "Financials"},
    {"ticker": "BUKA", "company_name": "PT Bukalapak.com Tbk", "sector": "Technology"},
    {"ticker": "BUMI", "company_name": "PT Bumi Resources Tbk", "sector": "Energy"},
    {"ticker": "CMRY", "company_name": "PT Cisarua Mountain Dairy Tbk", "sector": "Consumer Non-Cyclicals"},
    {"ticker": "CPIN", "company_name": "PT Charoen Pokphand Indonesia Tbk", "sector": "Consumer Non-Cyclicals"},
    {"ticker": "CTRA", "company_name": "PT Ciputra Development Tbk", "sector": "Properties & Real Estate"},
    {"ticker": "CUAN", "company_name": "PT Petrindo Jaya Kreasi Tbk", "sector": "Energy"},
    {"ticker": "DSSA", "company_name": "PT Dian Swastatika Sentosa Tbk", "sector": "Energy"},
    {"ticker": "ELSA", "company_name": "PT Elnusa Tbk", "sector": "Energy"},
    {"ticker": "EMTK", "company_name": "PT Elang Mahkota Teknologi Tbk", "sector": "Technology"},
    {"ticker": "ENRG", "company_name": "PT Energi Mega Persada Tbk", "sector": "Energy"},
    {"ticker": "ERAA", "company_name": "PT Erajaya Swasembada Tbk", "sector": "Consumer Cyclicals"},
    {"ticker": "ESSA", "company_name": "PT ESSA Industries Indonesia Tbk", "sector": "Basic Materials"},
    {"ticker": "EXCL", "company_name": "PT XL Axiata Tbk", "sector": "Infrastructures"},
    {"ticker": "GGRM", "company_name": "PT Gudang Garam Tbk", "sector": "Consumer Non-Cyclicals"},
    {"ticker": "GOTO", "company_name": "PT GoTo Gojek Tokopedia Tbk", "sector": "Technology"},
    {"ticker": "HEAL", "company_name": "PT Medikaloka Hermina Tbk", "sector": "Healthcare"},
    {"ticker": "HMSP", "company_name": "PT H.M. Sampoerna Tbk", "sector": "Consumer Non-Cyclicals"},
    {"ticker": "HRUM", "company_name": "PT Harum Energy Tbk", "sector": "Energy"},
    {"ticker": "ICBP", "company_name": "PT Indofood CBP Sukses Makmur Tbk", "sector": "Consumer Non-Cyclicals"},
    {"ticker": "INCO", "company_name": "PT Vale Indonesia Tbk", "sector": "Basic Materials"},
    {"ticker": "INDF", "company_name": "PT Indofood Sukses Makmur Tbk", "sector": "Consumer Non-Cyclicals"},
    {"ticker": "INDY", "company_name": "PT Indika Energy Tbk", "sector": "Energy"},
    {"ticker": "INKP", "company_name": "PT Indah Kiat Pulp & Paper Tbk", "sector": "Basic Materials"},
    {"ticker": "INTP", "company_name": "PT Indocement Tunggal Prakarsa Tbk", "sector": "Basic Materials"},
    {"ticker": "ISAT", "company_name": "PT Indosat Tbk", "sector": "Infrastructures"},
    {"ticker": "ITMG", "company_name": "PT Indo Tambangraya Megah Tbk", "sector": "Energy"},
    {"ticker": "JPFA", "company_name": "PT Japfa Comfeed Indonesia Tbk", "sector": "Consumer Non-Cyclicals"},
    {"ticker": "JSMR", "company_name": "PT Jasa Marga (Persero) Tbk", "sector": "Infrastructures"},
    {"ticker": "KLBF", "company_name": "PT Kalbe Farma Tbk", "sector": "Healthcare"},
    {"ticker": "MAPI", "company_name": "PT Mitra Adiperkasa Tbk", "sector": "Consumer Cyclicals"},
    {"ticker": "MBMA", "company_name": "PT Merdeka Battery Materials Tbk", "sector": "Basic Materials"},
    {"ticker": "MDKA", "company_name": "PT Merdeka Copper Gold Tbk", "sector": "Basic Materials"},
    {"ticker": "MEDC", "company_name": "PT Medco Energi Internasional Tbk", "sector": "Energy"},
    {"ticker": "MIKA", "company_name": "PT Mitra Keluarga Karyasehat Tbk", "sector": "Healthcare"},
    {"ticker": "MNCN", "company_name": "PT Media Nusantara Citra Tbk", "sector": "Consumer Cyclicals"},
    {"ticker": "MTEL", "company_name": "PT Dayamitra Telekomunikasi Tbk", "sector": "Infrastructures"},
    {"ticker": "MYOR", "company_name": "PT Mayora Indah Tbk", "sector": "Consumer Non-Cyclicals"},
    {"ticker": "NCKL", "company_name": "PT Trimegah Bangun Persada Tbk", "sector": "Basic Materials"},
    {"ticker": "NISP", "company_name": "PT Bank OCBC NISP Tbk", "sector": "Financials"},
    {"ticker": "PANI", "company_name": "PT Pantai Indah Kapuk Dua Tbk", "sector": "Properties & Real Estate"},
    {"ticker": "PGAS", "company_name": "PT Perusahaan Gas Negara Tbk", "sector": "Energy"},
    {"ticker": "PGEO", "company_name": "PT Pertamina Geothermal Energy Tbk", "sector": "Infrastructures"},
    {"ticker": "PNBN", "company_name": "PT Bank Pan Indonesia Tbk", "sector": "Financials"},
    {"ticker": "PTBA", "company_name": "PT Bukit Asam Tbk", "sector": "Energy"},
    {"ticker": "PTPP", "company_name": "PT PP (Persero) Tbk", "sector": "Infrastructures"},
    {"ticker": "PWON", "company_name": "PT Pakuwon Jati Tbk", "sector": "Properties & Real Estate"},
    {"ticker": "SCMA", "company_name": "PT Surya Citra Media Tbk", "sector": "Consumer Cyclicals"},
    {"ticker": "SIDO", "company_name": "PT Industri Jamu dan Farmasi Sido Muncul Tbk", "sector": "Healthcare"},
    {"ticker": "SILO", "company_name": "PT Siloam International Hospitals Tbk", "sector": "Healthcare"},
    {"ticker": "SMGR", "company_name": "PT Semen Indonesia (Persero) Tbk", "sector": "Basic Materials"},
    {"ticker": "SMRA", "company_name": "PT Summarecon Agung Tbk", "sector": "Properties & Real Estate"},
    {"ticker": "SRTG", "company_name": "PT Saratoga Investama Sedaya Tbk", "sector": "Financials"},
    {"ticker": "SSIA", "company_name": "PT Surya Semesta Internusa Tbk", "sector": "Infrastructures"},
    {"ticker": "TAPG", "company_name": "PT Triputra Agro Persada Tbk", "sector": "Consumer Non-Cyclicals"},
    {"ticker": "TBIG", "company_name": "PT Tower Bersama Infrastructure Tbk", "sector": "Infrastructures"},
    {"ticker": "TINS", "company_name": "PT Timah Tbk", "sector": "Basic Materials"},
    {"ticker": "TKIM", "company_name": "PT Pabrik Kertas Tjiwi Kimia Tbk", "sector": "Basic Materials"},
    {"ticker": "TLKM", "company_name": "PT Telkom Indonesia (Persero) Tbk", "sector": "Infrastructures"},
    {"ticker": "TOWR", "company_name": "PT Sarana Menara Nusantara Tbk", "sector": "Infrastructures"},
    {"ticker": "TPIA", "company_name": "PT Chandra Asri Pacific Tbk", "sector": "Basic Materials"},
    {"ticker": "UNTR", "company_name": "PT United Tractors Tbk", "sector": "Industrials"},
    {"ticker": "UNVR", "company_name": "PT Unilever Indonesia Tbk", "sector": "Consumer Non-Cyclicals"},
    {"ticker": "WIKA", "company_name": "PT Wijaya Karya (Persero) Tbk", "sector": "Infrastructures"},
]

_TICKER_MAP: Dict[str, Dict[str, str]] = {item["ticker"]: item for item in IDX_MASTER_TICKERS}


def get_company_name(ticker: str) -> str:
    """Return company name for an IDX ticker code, or empty string if unknown."""
    entry = _TICKER_MAP.get((ticker or "").strip().upper())
    return entry["company_name"] if entry else ""


def search_idx_tickers(query: str) -> List[Dict[str, str]]:
    """Search master IDX tickers by code, company name, or sector."""
    q = (query or "").strip().lower()
    if not q:
        return IDX_MASTER_TICKERS
    return [
        item
        for item in IDX_MASTER_TICKERS
        if q in item["ticker"].lower()
        or q in item["company_name"].lower()
        or q in item["sector"].lower()
    ]
