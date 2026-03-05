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

# -------- Extração Unificada e Blindada --------
@st.cache_data(ttl=3600)
def fetch_all_data(days_limit, etf_ticker):
    end = datetime.today()
    start = end - timedelta(days=days_limit)
    
    symbols = {'BTC': 'BTC-USD', 'Energy': 'ETH-USD', 'Silicon': 'RNDR-USD', 'Data': 'FIL-USD'}
    data_dict = {}
    
    # Extrai Cripto
    for name, sym in symbols.items():
        df = yf.download(sym, start=start, end=end, progress=False)
        series = df['Close'].squeeze() if isinstance(df['Close'], pd.DataFrame) else df['Close']
        # BLINDAGEM: Zera horas, minutos e fusos. Foca só no DIA exato.
        series.index = pd.to_datetime(series.index).tz_localize(None).normalize()
        series = series[~series.index.duplicated(keep='last')]
        data_dict[name] = series
        
    df_main = pd.DataFrame(data_dict)
    
    # Extrai Wall Street
    df_etf = yf.download(etf_ticker, start=start, end=end, progress=False)
    etf_vol = df_etf['Volume'].squeeze() if isinstance(df_etf['Volume'], pd.DataFrame) else df_etf['Volume']
    # BLINDAGEM: Mesma coisa para o ETF.
    etf_vol.index = pd.to_datetime(etf_vol.index).tz_localize(None).normalize()
    etf_vol = etf_vol[~etf_vol.index.duplicated(keep='last')]
    
    df_final = df_main.join(etf_vol.rename(etf_ticker), how='left')
    return df_final

# -------- Processamento Tático --------
with st.spinner('Forçando a porta traseira de Wall Street...'):
    df = fetch_all_data(days, ticker_etf)

# Tática de Sobrevivência de Dados: preenche finais de semana e buracos
df[ticker_etf] = df[ticker_etf].ffill().bfill() # ffill joga pra frente, bfill garante o início
df.dropna(inplace=True) # Agora é seguro

if df.empty:
    st.error("Falha na varredura. A máquina secou o banco de dados. Verifique a API do Yahoo Finance.")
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
    
    # Pega o último dado limpo
    whale_status = df['Whale_Activity'].iloc[-1]
    col3.metric("Anomalia de Baleia (IBIT)", f"{whale_status:.2f}x", 
                delta="ALERTA DE INJEÇÃO" if whale_status > 1.5 else "Silêncio", 
                delta_color="inverse" if whale_status > 1.5 else "off")

    st.markdown("---")
    st.write("**Preço do Ativo Alvo (BTC)**")
    st.line_chart(df['BTC'], color="#F7931A")

    st.write("**Termômetro de Custo (InfraHeat Original)**")
    st.line_chart(df['InfraHeat_Cost'], color="#FF4B4B")

    st.write(f"**Atividade Institucional ({ticker_etf} Multiplicador de Volume)**")
    st.bar_chart(df['Whale_Activity'], color="#1f77b4")
