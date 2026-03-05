import streamlit as st
import ccxt
import yfinance as yf
import pandas as pd
import numpy as np
from datetime import datetime, timedelta

# -------- Configurações da Interface --------
st.set_page_config(page_title="InfraHeat 2.0 | Radar Macro", layout="wide", page_icon="🐺")
st.title("📡 InfraHeat 2.0: Rastreador Institucional")
st.markdown("**Lei de Operação:** Explorar, Extrair, Arrecadar.")

# -------- Parâmetros de Extração (Barra Lateral) --------
st.sidebar.header("Módulo de Controle")
days = st.sidebar.slider("Dias de Rastreio (Exploração):", 30, 180, 90)
ticker_etf = st.sidebar.text_input("Ticker do ETF (Baleia):", "IBIT")

W_ENERGY, W_SILICON, W_DATA = 0.35, 0.40, 0.25

# -------- Funções Táticas --------
def zscore(series):
    return (series - series.mean()) / (series.std() if series.std() != 0 else 1)

@st.cache_data(ttl=3600) # Mantém o dado em cache por 1 hora para economizar processamento
def fetch_crypto_data(days_limit):
    ex = ccxt.binance({"enableRateLimit": True})
    symbols = {'BTC': 'BTC/USDT', 'Energy': 'ETH/USDT', 'Silicon': 'RNDR/USDT', 'Data': 'FIL/USDT'}
    data_dict = {}
    
    for name, sym in symbols.items():
        ohlcv = ex.fetch_ohlcv(sym, '1d', limit=days_limit)
        df = pd.DataFrame(ohlcv, columns=['timestamp', 'open', 'high', 'low', 'close', 'volume'])
        df['timestamp'] = pd.to_datetime(df['timestamp'], unit='ms')
        df.set_index('timestamp', inplace=True)
        data_dict[name] = df['close']
    return pd.DataFrame(data_dict)

@st.cache_data(ttl=3600)
def fetch_etf_data(ticker, days_limit):
    end = datetime.today()
    start = end - timedelta(days=days_limit)
    df = yf.download(ticker, start=start, end=end, progress=False)
    return df['Volume']

# -------- Execução da Extração --------
with st.spinner('Extraindo dados da Binance e Wall Street...'):
    df_crypto = fetch_crypto_data(days)
    etf_vol = fetch_etf_data(ticker_etf, days)

# Alinhamento de fusos e preenchimento de buracos (Finais de Semana)
etf_vol.index = etf_vol.index.tz_localize(None)
df = df_crypto.join(etf_vol.rename(ticker_etf), how='left')
df[ticker_etf] = df[ticker_etf].ffill() # Repete o volume de sexta no sab/dom
df.dropna(inplace=True)

# -------- O Motor Matemático (Extração) --------
df['z_Energy'] = zscore(df['Energy'])
df['z_Silicon'] = zscore(df['Silicon'])
df['z_Data'] = zscore(df['Data'])

# Custo Base
df['InfraHeat_Cost'] = (W_ENERGY * df['z_Energy']) + (W_SILICON * df['z_Silicon']) + (W_DATA * df['z_Data'])

# Rastreio de Baleia (Anomalia de Volume)
df['ETF_Vol_MA7'] = df[ticker_etf].rolling(window=7).mean()
df['Whale_Activity'] = df[ticker_etf] / df['ETF_Vol_MA7']

# -------- Apresentação para Arrecadação (Dashboard) --------
st.subheader("Painel de Visão Simultânea")

# Métricas de topo para olhar rápido no celular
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

st.write(f"**Atividade Institucional ({ticker_etf} Volume Multiplier)** - *Picos acima de 1.5 indicam movimentação pesada*")
st.bar_chart(df['Whale_Activity'], color="#1f77b4")