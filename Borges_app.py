import streamlit as st
import yfinance as yf
import pandas as pd
import numpy as np
from datetime import datetime, timedelta

# -------- Configurações da Interface --------
st.set_page_config(page_title="InfraHeat 2.0 | Radar Macro", layout="wide", page_icon="🐺")
st.title("📡 InfraHeat 2.0: Rastreador Institucional")
st.markdown("**Lei de Operação:** Explorar, Extrair, Arrecadar.")

# -------- Parâmetros de Extração --------
st.sidebar.header("Módulo de Controle")
days = st.sidebar.slider("Dias de Rastreio (Exploração):", 30, 180, 90)
ticker_etf = st.sidebar.text_input("Ticker do ETF (Baleia):", "IBIT")

W_ENERGY, W_SILICON, W_DATA = 0.35, 0.40, 0.25

def zscore(series):
    return (series - series.mean()) / (series.std() if series.std() != 0 else 1)

# -------- Extração Furtiva (Bypass Anti-Bot) --------
@st.cache_data(ttl=3600)
def fetch_stealth_data(days_limit, etf_ticker):
    end = datetime.today()
    start = end - timedelta(days=days_limit)
    
    # Cria uma fundação sólida de datas
    date_range = pd.date_range(start=start, end=end, freq='D')
    df_main = pd.DataFrame(index=date_range)
    
    symbols = {'BTC': 'BTC-USD', 'Energy': 'ETH-USD', 'Silicon': 'RNDR-USD', 'Data': 'FIL-USD'}
    
    # Infiltração 1: Cripto
    for name, sym in symbols.items():
        try:
            t = yf.Ticker(sym)
            hist = t.history(start=start, end=end)
            if not hist.empty:
                hist.index = hist.index.tz_localize(None).normalize()
                hist = hist[~hist.index.duplicated()]
                df_main[name] = hist['Close']
        except Exception:
            pass # Se der erro em um, ignora e segue a extração
            
    # Infiltração 2: ETF de Wall Street
    try:
        t_etf = yf.Ticker(etf_ticker)
        hist_etf = t_etf.history(start=start, end=end)
        if not hist_etf.empty:
            hist_etf.index = hist_etf.index.tz_localize(None).normalize()
            hist_etf = hist_etf[~hist_etf.index.duplicated()]
            df_main[etf_ticker] = hist_etf['Volume']
    except Exception:
        pass

    return df_main

# -------- Processamento Tático --------
with st.spinner('Infiltrando servidores institucionais...'):
    df = fetch_stealth_data(days, ticker_etf)

# Repara o banco de dados (Cobre os finais de semana e buracos da API)
df.ffill(inplace=True)
df.bfill(inplace=True)
df.dropna(inplace=True)

if df.empty or 'BTC' not in df.columns or ticker_etf not in df.columns:
    st.error("O bloqueio persiste. Wall Street cortou o sinal do IP da nuvem temporariamente.")
    st.info("Tática Alternativa: Execute este script localmente no seu computador, o seu IP do Brasil não está bloqueado.")
else:
    # Motor Matemático
    df['z_Energy'] = zscore(df['Energy'])
    df['z_Silicon'] = zscore(df['Silicon'])
    df['z_Data'] = zscore(df['Data'])

    df['InfraHeat_Cost'] = (W_ENERGY * df['z_Energy']) + (W_SILICON * df['z_Silicon']) + (W_DATA * df['z_Data'])

    df['ETF_Vol_MA7'] = df[ticker_etf].rolling(window=7).mean()
    df['Whale_Activity'] = df[ticker_etf] / (df['ETF_Vol_MA7'].replace(0, 1))

    # -------- Painel de Arrecadação --------
    st.subheader("Painel de Visão Simultânea")

    col1, col2, col3 = st.columns(3)
    col1.metric("Preço BTC (USDT)", f"${df['BTC'].iloc[-1]:.2f}")
    col2.metric("Pressão de Custo (Infra)", f"{df['InfraHeat_Cost'].iloc[-1]:.2f}")
    
    whale_status = df['Whale_Activity'].iloc[-1]
    col3.metric("Anomalia de Baleia (IBIT)", f"{whale_status:.2f}x", 
                delta="ALERTA DE INJEÇÃO" if whale_status > 1.5 else "Silêncio Operacional", 
                delta_color="inverse" if whale_status > 1.5 else "off")

    st.markdown("---")
    st.write("**Preço do Ativo Alvo (BTC)**")
    st.line_chart(df['BTC'], color="#F7931A")

    st.write("**Termômetro de Custo (InfraHeat Original)**")
    st.line_chart(df['InfraHeat_Cost'], color="#FF4B4B")

    st.write(f"**Atividade Institucional ({ticker_etf} Multiplicador de Volume)**")
    st.bar_chart(df['Whale_Activity'], color="#1f77b4")
