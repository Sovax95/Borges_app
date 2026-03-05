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

# -------- Extração Unificada (Via Yahoo Finance) --------
@st.cache_data(ttl=3600)
def fetch_all_data(days_limit, etf_ticker):
    end = datetime.today()
    start = end - timedelta(days=days_limit)
    
    # Mapeamento dos ativos de cripto no Yahoo Finance
    symbols = {'BTC': 'BTC-USD', 'Energy': 'ETH-USD', 'Silicon': 'RNDR-USD', 'Data': 'FIL-USD'}
    data_dict = {}
    
    # Extrai o Custo de Produção e o BTC
    for name, sym in symbols.items():
        df = yf.download(sym, start=start, end=end, progress=False)
        # O Yahoo Finance mais recente pode retornar um DataFrame multi-nível, isso garante que peguemos a série certa
        data_dict[name] = df['Close'].squeeze() if isinstance(df['Close'], pd.DataFrame) else df['Close']
        
    df_main = pd.DataFrame(data_dict)
    
    # Extrai o Rastro da Baleia (Volume do ETF)
    df_etf = yf.download(etf_ticker, start=start, end=end, progress=False)
    etf_vol = df_etf['Volume'].squeeze() if isinstance(df_etf['Volume'], pd.DataFrame) else df_etf['Volume']
    
    # Remove fuso horário para alinhar perfeitamente
    etf_vol.index = etf_vol.index.tz_localize(None)
    df_main.index = df_main.index.tz_localize(None)
    
    df_final = df_main.join(etf_vol.rename(etf_ticker), how='left')
    return df_final

# -------- Processamento Tático --------
with st.spinner('Mapeando a rede...'):
    df = fetch_all_data(days, ticker_etf)

# Preenche buracos de fim de semana de Wall Street e limpa o resto
df[ticker_etf] = df[ticker_etf].ffill()
df.dropna(inplace=True)

# Motor Matemático
df['z_Energy'] = zscore(df['Energy'])
df['z_Silicon'] = zscore(df['Silicon'])
df['z_Data'] = zscore(df['Data'])

df['InfraHeat_Cost'] = (W_ENERGY * df['z_Energy']) + (W_SILICON * df['z_Silicon']) + (W_DATA * df['z_Data'])

df['ETF_Vol_MA7'] = df[ticker_etf].rolling(window=7).mean()
df['Whale_Activity'] = df[ticker_etf] / df['ETF_Vol_MA7']

# -------- Painel de Arrecadação --------
st.subheader("Painel de Visão Simultânea")

col1, col2, col3 = st.columns(3)
col1.metric("Preço BTC (USDT)", f"${df['BTC'].iloc[-1]:.2f}")
col2.metric("Pressão de Custo (Infra)", f"{df['InfraHeat_Cost'].iloc[-1]:.2f}")
whale_status = df['Whale_Activity'].iloc[-1]
col3.metric("Anomalia de Baleia (IBIT)", f"{whale_status:.2f}x", 
            delta="ALERTA DE INJEÇÃO" if whale_status > 1.5 else "Normal", 
            delta_color="inverse" if whale_status > 1.5 else "off")

st.markdown("---")
st.write("**Preço do Ativo Alvo (BTC)**")
st.line_chart(df['BTC'], color="#F7931A")

st.write("**Termômetro de Custo (InfraHeat Original)**")
st.line_chart(df['InfraHeat_Cost'], color="#FF4B4B")

st.write(f"**Atividade Institucional ({ticker_etf} Volume Multiplier)**")
st.bar_chart(df['Whale_Activity'], color="#1f77b4")
