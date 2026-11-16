import streamlit as st
import yfinance as yf
import pandas as pd

st.set_page_config(page_title="InfraHeat 2.0 | Radar Macro", layout="wide", page_icon="🐺")
st.title("📡 InfraHeat 2.0: Rastreador Institucional (Modo Resiliente)")

days = st.sidebar.slider("Dias de Rastreio:", 30, 180, 90)
ticker_etf = st.sidebar.text_input("Ticker do ETF (Baleia):", "IBIT")

# -------- Extração Ativo por Ativo (Prova de Falhas) --------
df = pd.DataFrame()

with st.spinner('Extraindo blocos isolados...'):
    ativos = {'BTC': 'BTC-USD', 'Energy': 'ETH-USD', 'Silicon': 'RENDER-USD', 'Data': 'FIL-USD'}
    
    # Extrai o Custo Base
    for nome, ticker in ativos.items():
        try:
            dados = yf.download(ticker, period="200d", progress=False)
            if not dados.empty:
                serie = dados['Close'].squeeze()
                serie.index = pd.to_datetime(serie.index).tz_localize(None).normalize()
                df[nome] = serie[~serie.index.duplicated()]
        except:
            st.warning(f"Falha ao extrair {nome}. O radar tentará compensar.")

    # Extrai o ETF separadamente
    try:
        dados_etf = yf.download(ticker_etf, period="200d", progress=False)
        if not dados_etf.empty:
            serie_etf = dados_etf['Volume'].squeeze()
            serie_etf.index = pd.to_datetime(serie_etf.index).tz_localize(None).normalize()
            df['Whale_Vol'] = serie_etf[~serie_etf.index.duplicated()]
    except:
        st.warning(f"Falha ao extrair ETF {ticker_etf}. Wall Street bloqueou a porta.")

# -------- Reparo Tático (Sem Granada) --------
# Em vez de dropna() apagar tudo, ffill e bfill preenchem os buracos com dados reais
df = df.ffill().bfill()
df = df.tail(days)

if df.empty or 'BTC' not in df.columns:
    st.error("Falha Crítica Total. O Yahoo Finance cortou a conexão do seu IP.")
else:
    # -------- O Motor Matemático --------
    def zscore(s): return (s - s.mean()) / (s.std() if s.std() != 0 else 1)

    # Garante que os custos existam antes de calcular
    for col in ['Energy', 'Silicon', 'Data']:
        if col not in df.columns: df[col] = 0

    df['Infra_Cost'] = (0.35 * zscore(df['Energy'])) + (0.40 * zscore(df['Silicon'])) + (0.25 * zscore(df['Data']))
    
    if 'Whale_Vol' in df.columns:
        df['Vol_MA7'] = df['Whale_Vol'].rolling(7).mean()
        df['Whale_Activity'] = df['Whale_Vol'] / df['Vol_MA7'].replace(0, 1)
    else:
        df['Whale_Activity'] = 1.0 # Silêncio forçado se não tiver dados da baleia

    # -------- Painel de Arrecadação --------
    st.subheader("Painel de Visão Simultânea")

    col1, col2, col3 = st.columns(3)
    col1.metric("Preço BTC (USDT)", f"${df['BTC'].iloc[-1]:.2f}")
    col2.metric("Pressão de Custo (Infra)", f"{df['Infra_Cost'].iloc[-1]:.2f}")
    
    whale = df['Whale_Activity'].iloc[-1]
    col3.metric("Anomalia de Baleia (IBIT)", f"{whale:.2f}x", 
                delta="ALERTA DE INJEÇÃO" if whale > 1.5 else "Silêncio Operacional", 
                delta_color="inverse" if whale > 1.5 else "off")

    st.markdown("---")
    st.write("**Preço do Ativo Alvo (BTC)**")
    st.line_chart(df['BTC'], color="#F7931A")

    st.write("**Termômetro de Custo (InfraHeat Original)**")
    st.line_chart(df['Infra_Cost'], color="#FF4B4B")

    st.write("**Atividade Institucional (Multiplicador de Volume IBIT)**")
    st.bar_chart(df['Whale_Activity'], color="#1f77b4")
