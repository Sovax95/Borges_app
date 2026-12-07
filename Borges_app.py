"""InfraHeat 4.1: arquivo único (não precisa de core.py)."""
import smtplib
from concurrent.futures import ThreadPoolExecutor
from email.message import EmailMessage

import numpy as np
import pandas as pd
import requests
import streamlit as st
import yfinance as yf

ATIVOS = {"BTC": "BTC-USD", "Energy": "ETH-USD", "Silicon": "RENDER-USD", "Data": "FIL-USD"}
ETFS = ["IBIT", "FBTC", "ARKB", "BITB", "GBTC", "HODL"]
PESOS = {"Energy": 0.30, "Silicon": 0.35, "Data": 0.20, "Hash": 0.15}
FUNDING_EXTREMO = 0.0003  # 0,03% por 8h


# ===================== DADOS =====================
def com_prazo(fn, segundos, *args):
    """Roda fn com limite de tempo. Se estourar ou falhar, devolve None (nunca trava o app)."""
    ex = ThreadPoolExecutor(max_workers=1)
    fut = ex.submit(fn, *args)
    try:
        return fut.result(timeout=segundos)
    except Exception:
        return None
    finally:
        ex.shutdown(wait=False)


def limpar(s):
    s = s.dropna().copy()
    s.index = pd.to_datetime(s.index).tz_localize(None).normalize()
    return s[~s.index.duplicated()]


def get_json(url, params=None):
    try:
        r = requests.get(url, params=params, timeout=6)
        r.raise_for_status()
        return r.json()
    except Exception:
        return None


def hashrate():
    """Hashrate do Bitcoin (mempool.space), em EH/s."""
    j = get_json("https://mempool.space/api/v1/mining/hashrate/6m")
    try:
        h = j["hashrates"]
        s = pd.Series([float(x["avgHashrate"]) / 1e18 for x in h],
                      index=pd.to_datetime([x["timestamp"] for x in h], unit="s"))
        return limpar(s).astype("float64")
    except Exception:
        return None


def funding():
    """Funding do BTC perpétuo: Binance, com OKX de reserva."""
    j = get_json("https://fapi.binance.com/fapi/v1/fundingRate", {"symbol": "BTCUSDT", "limit": 1000})
    try:
        t = pd.to_datetime([x["fundingTime"] for x in j], unit="ms")
        v = [float(x["fundingRate"]) for x in j]
    except Exception:
        j = get_json("https://www.okx.com/api/v5/public/funding-rate-history",
                     {"instId": "BTC-USDT-SWAP", "limit": 100})
        try:
            d = j["data"]
            t = pd.to_datetime([int(x["fundingTime"]) for x in d], unit="ms")
            v = [float(x["fundingRate"]) for x in d]
        except Exception:
            return None
    s = pd.Series(v, index=pd.to_datetime(t).normalize())
    return s.groupby(level=0).mean()


def baixar(tickers):
    return yf.download(list(tickers), period="260d", auto_adjust=True,
                       progress=False, group_by="column", timeout=20, threads=False)


def montar(etfs):
    """Retorna (df, avisos). Levanta erro se não houver dados do BTC."""
    raw = com_prazo(baixar, 60, tuple(ATIVOS.values()) + tuple(etfs))
    if raw is None or raw.empty:
        raise RuntimeError("O Yahoo Finance não respondeu. Tente atualizar em alguns minutos.")
    close, vol = raw["Close"], raw["Volume"]
    df, aviso = pd.DataFrame(), []

    for n, tk in ATIVOS.items():
        if tk in close.columns and close[tk].notna().any():
            df[n] = limpar(close[tk])
        else:
            aviso.append(n)
    if "BTC" not in df.columns:
        raise RuntimeError("Sem dados do BTC.")
    df = df.ffill().bfill()

    # Fluxo institucional: volume em dólares somado entre os ETFs
    fluxo = {tk: limpar(close[tk] * vol[tk]) for tk in etfs
             if tk in close.columns and tk in vol.columns and vol[tk].notna().any()}
    F = pd.DataFrame(fluxo).dropna() if fluxo else pd.DataFrame()
    if len(F) > 8:
        for tk in F.columns:
            df[f"Act_{tk}"] = (F[tk] / F[tk].rolling(7).mean()).reindex(df.index)
        tot = F.sum(axis=1)
        df["Whale_Flow"] = tot.reindex(df.index)
        df["Whale_Activity"] = (tot / tot.rolling(7).mean()).reindex(df.index)
    else:
        df["Whale_Flow"] = np.nan
        df["Whale_Activity"] = np.nan
        aviso.append("ETFs")

    h = com_prazo(hashrate, 12)
    if h is not None and len(h):
        df["Hash"] = h.reindex(df.index).ffill().bfill()
    else:
        df["Hash"] = np.nan
        aviso.append("Hashrate")

    f = com_prazo(funding, 15)
    if f is not None and len(f):
        df["Funding"] = f.reindex(df.index).ffill(limit=2)
    else:
        df["Funding"] = np.nan
        aviso.append("Funding")

    df = df.apply(pd.to_numeric, errors="coerce").astype("float64")
    return df, aviso


# ===================== MOTOR =====================
def zs(s, w=None):
    if w:
        sd = s.rolling(w).std().replace(0, np.nan)
        return (s - s.rolling(w).mean()) / sd
    sd = s.std()
    return (s - s.mean()) / (sd if sd and not np.isnan(sd) else 1)


def ultimo(s):
    s = s.dropna()
    return float(s.iloc[-1]) if len(s) else np.nan


def motor(df, pesos, janela=14, z_window=None):
    d = df.copy()
    comp = {k: w for k, w in pesos.items() if k in d and w > 0 and d[k].notna().any()}
    tot = sum(comp.values())
    if not tot:
        raise ValueError("Nenhum componente de custo disponível (pesos zerados ou sem dados).")
    d["Infra_Cost"] = sum((w / tot) * zs(d[k], z_window) for k, w in comp.items())
    d["BTC_Z"] = zs(d["BTC"], z_window)
    d["Divergencia"] = d["BTC_Z"] - d["Infra_Cost"]
    d["BTC_Ret"] = d["BTC"].pct_change()
    d["Corr_Rolling"] = d["BTC_Ret"].rolling(janela).corr(d["Infra_Cost"].diff())
    return d


def regime(r, limiar):
    w, dv, i, f = r["whale"], r["div"], r["infra"], r["funding"]
    alerta = not np.isnan(w) and w > limiar
    if alerta and dv < -0.5:
        t = "🟢 Acumulação institucional (BTC barato vs custo)"
    elif alerta and dv > 0.5:
        t = "🟠 Baleia ativa com preço esticado"
    elif i > 1 and dv < -0.5:
        t = "🔵 Custo alto, preço atrasado"
    elif dv > 1:
        t = "🔴 Preço esticado vs custo"
    else:
        t = "⚪ Neutro"
    if not np.isnan(f) and f > FUNDING_EXTREMO:
        t += " ⚠️ funding esticado (alavancagem alta)"
    return t


def resumo(d, limiar):
    r = dict(btc=float(d["BTC"].iloc[-1]), ret=float(d["BTC_Ret"].iloc[-1] * 100),
             infra=ultimo(d["Infra_Cost"]), div=ultimo(d["Divergencia"]),
             whale=ultimo(d["Whale_Activity"]), funding=ultimo(d["Funding"]))
    r["regime"] = regime(r, limiar)
    return r


def backtest(d, limiar, div_max, hold):
    """Compra no fechamento se baleia > limiar e divergência < div_max; vende após `hold` dias."""
    px = d["BTC"]
    sinal = ((d["Whale_Activity"] > limiar) & (d["Divergencia"] < div_max)).values
    trades, livre = [], 0
    for p in np.where(sinal)[0]:
        if p < livre or p + hold >= len(d):
            continue
        trades.append({"entrada": d.index[p], "saida": d.index[p + hold],
                       "retorno_%": (px.iloc[p + hold] / px.iloc[p] - 1) * 100})
        livre = p + hold
    base = ((px.shift(-hold) / px - 1) * 100).dropna()
    return pd.DataFrame(trades), base


# ===================== ALERTAS =====================
def mensagem(r, etfs):
    f = "n/d" if np.isnan(r["funding"]) else f"{r['funding'] * 100:.3f}%"
    w = "n/d" if np.isnan(r["whale"]) else f"{r['whale']:.2f}x"
    return (f"📡 InfraHeat\nBTC ${r['btc']:,.0f} ({r['ret']:+.2f}%)\n"
            f"Baleia ({'+'.join(etfs)}): {w}\n"
            f"Custo infra: {r['infra']:+.2f} | Divergência: {r['div']:+.2f}\n"
            f"Funding: {f}\nRegime: {r['regime']}")


def enviar_telegram(token, chat_id, texto):
    try:
        r = requests.post(f"https://api.telegram.org/bot{token}/sendMessage",
                          data={"chat_id": chat_id, "text": texto}, timeout=10)
        return r.ok
    except Exception:
        return False


def enviar_email(host, port, user, pwd, to, assunto, texto):
    try:
        m = EmailMessage()
        m["From"], m["To"], m["Subject"] = user, to, assunto
        m.set_content(texto)
        with smtplib.SMTP_SSL(host, int(port), timeout=10) as s:
            s.login(user, pwd)
            s.send_message(m)
        return True
    except Exception:
        return False


# ===================== INTERFACE =====================
st.set_page_config(page_title="InfraHeat 4.1 | Radar Macro", layout="wide", page_icon="🐺")
st.title("📡 InfraHeat 4.1")
st.caption("Custo de infraestrutura + fluxo de ETFs + hashrate + funding. Educacional, não é recomendação financeira.")

sb = st.sidebar
sb.header("Parâmetros")
days = sb.slider("Dias de rastreio", 30, 180, 90)
etfs = sb.multiselect("ETFs (baleias)", ETFS, default=["IBIT", "FBTC", "ARKB"]) or ["IBIT"]
limiar = sb.slider("Limiar de alerta de baleia (x)", 1.2, 3.0, 1.5, 0.1)
janela = sb.slider("Janela da correlação (dias)", 7, 30, 14)
sb.subheader("Pesos do Infra Cost")
pesos = {
    "Energy": sb.slider("Energia (ETH)", 0.0, 1.0, PESOS["Energy"], 0.05),
    "Silicon": sb.slider("Silício (RENDER)", 0.0, 1.0, PESOS["Silicon"], 0.05),
    "Data": sb.slider("Dados (FIL)", 0.0, 1.0, PESOS["Data"], 0.05),
    "Hash": sb.slider("Hashrate BTC", 0.0, 1.0, PESOS["Hash"], 0.05),
}


@st.cache_data(ttl=3600, show_spinner=False)
def carregar(etfs: tuple):
    return montar(etfs)  # erros não entram no cache


def segredo(k):
    try:
        return st.secrets.get(k)
    except Exception:
        return None


if sb.button("🔄 Atualizar dados"):
    carregar.clear()

try:
    with st.spinner("Extraindo dados (até 1 min na primeira vez)..."):
        full, aviso = carregar(tuple(etfs))
except Exception as e:
    st.error(f"Falha ao carregar: {e}")
    st.stop()

if aviso:
    st.warning("Sem dados para: " + ", ".join(aviso) + ". Essas camadas ficam desativadas.")

try:
    d = motor(full.tail(days), pesos, janela)
except ValueError as e:
    st.error(str(e))
    st.stop()

r = resumo(d, limiar)
nan = np.isnan

a, b = st.columns(2)
a.metric("Preço BTC", f"${r['btc']:,.0f}", f"{r['ret']:+.2f}%")
b.metric("Pressão de Custo", "n/d" if nan(r["infra"]) else f"{r['infra']:.2f}")
c, e = st.columns(2)
alerta = (not nan(r["whale"])) and r["whale"] > limiar
c.metric("Baleia (ETFs somados)", "n/d" if nan(r["whale"]) else f"{r['whale']:.2f}x",
         delta="ALERTA" if alerta else "Silêncio", delta_color="inverse" if alerta else "off")
e.metric("Divergência (BTC − Custo)", "n/d" if nan(r["div"]) else f"{r['div']:+.2f}")
g, h = st.columns(2)
g.metric("Funding BTC (8h)", "n/d" if nan(r["funding"]) else f"{r['funding'] * 100:.3f}%")
hs = d["Hash"].dropna()
h.metric("Hashrate 30d", "n/d" if len(hs) < 2 else f"{(hs.iloc[-1] / hs.iloc[-min(30, len(hs))] - 1) * 100:+.1f}%")

st.info(f"**Regime atual:** {r['regime']}")

t1, t2, t3, t4, t5, t6 = st.tabs(["📈 Geral", "🐋 ETFs", "🔗 Correlação", "🔔 Alertas", "🧪 Backtest", "💾 Dados"])

with t1:
    st.write("**BTC (z-score) vs Infra Cost**")
    st.line_chart(d[["BTC_Z", "Infra_Cost"]], color=["#F7931A", "#FF4B4B"])
    st.write("**Divergência** (acima de 0 = preço à frente do custo)")
    st.area_chart(d["Divergencia"], color="#8e44ad")
    if d["Funding"].notna().any():
        st.write("**Funding rate diário médio (%)**")
        st.line_chart(d["Funding"] * 100, color="#e67e22")
    if d["Hash"].notna().any():
        st.write("**Hashrate BTC (EH/s)**")
        st.line_chart(d["Hash"], color="#16a085")

with t2:
    if d["Whale_Flow"].notna().any():
        st.write("**Volume financeiro somado (US$ milhões)**")
        st.bar_chart(d["Whale_Flow"] / 1e6, color="#1f77b4")
        st.write("**Anomalia somada (x média 7d)**")
        st.bar_chart(d["Whale_Activity"], color="#2980b9")
        cols = [c_ for c_ in d.columns if c_.startswith("Act_")]
        if len(cols) > 1:
            st.write("**Anomalia por ETF**")
            st.line_chart(d[cols].rename(columns=lambda x: x[4:]))
    else:
        st.warning("Sem dados de ETFs.")

with t3:
    st.write(f"**Correlação móvel ({janela}d):** retorno do BTC vs variação do Infra Cost")
    st.line_chart(d["Corr_Rolling"], color="#2ecc71")
    st.write("**Lead-lag:** o Infra Cost antecipa o BTC? (lag em dias)")
    dinfra = d["Infra_Cost"].diff()
    lags = pd.Series({f"{k}d": dinfra.shift(k).corr(d["BTC_Ret"]) for k in range(0, 11)}).dropna()
    if not lags.empty:
        st.bar_chart(lags)
        m = lags.abs().idxmax()
        st.caption(f"Maior correlação absoluta no lag {m} ({lags[m]:+.2f}). Perto de zero = relação fraca.")
    cols = [c_ for c_ in ["BTC", "Energy", "Silicon", "Data", "Hash"] if c_ in d.columns and d[c_].notna().any()]
    st.write("**Matriz de correlação dos retornos**")
    st.dataframe(d[cols].pct_change().corr().round(2), width="stretch")

with t4:
    al = d[d["Whale_Activity"] > limiar][["BTC", "Whale_Flow", "Whale_Activity", "Infra_Cost", "Divergencia"]]
    st.write(f"**{len(al)} dia(s) acima de {limiar:.1f}x** nos últimos {days} dias")
    if not al.empty:
        fut = (d["BTC"].pct_change(5).shift(-5) * 100).reindex(al.index)
        st.dataframe(al.assign(**{"BTC_5d_depois_%": fut}).sort_index(ascending=False).round(2),
                     width="stretch")
    st.markdown("**Enviar status agora**")
    msg = mensagem(r, etfs)
    st.code(msg)
    k1, k2 = st.columns(2)
    if k1.button("Telegram"):
        tk, ch = segredo("TELEGRAM_TOKEN"), segredo("TELEGRAM_CHAT_ID")
        if not (tk and ch):
            st.error("Defina TELEGRAM_TOKEN e TELEGRAM_CHAT_ID em Secrets.")
        elif enviar_telegram(tk, ch, msg):
            st.success("Enviado ✅")
        else:
            st.error("Falha no envio.")
    if k2.button("E-mail"):
        s = {k: segredo(k) for k in ["SMTP_HOST", "SMTP_PORT", "SMTP_USER", "SMTP_PASS", "EMAIL_TO"]}
        if not all(s.values()):
            st.error("Defina SMTP_HOST, SMTP_PORT, SMTP_USER, SMTP_PASS e EMAIL_TO em Secrets.")
        elif enviar_email(s["SMTP_HOST"], s["SMTP_PORT"], s["SMTP_USER"], s["SMTP_PASS"],
                          s["EMAIL_TO"], "InfraHeat", msg):
            st.success("Enviado ✅")
        else:
            st.error("Falha no envio.")

with t5:
    st.write("Regra: **baleia > limiar** e **divergência < máximo** → compra no fechamento, vende após N dias.")
    hold = st.slider("Dias de holding", 3, 30, 5)
    thr = st.slider("Divergência máxima para entrar", -2.0, 0.0, -0.5, 0.1)
    bt = motor(full, pesos, janela, z_window=60)  # z-score móvel: sem olhar o futuro
    trades, base = backtest(bt, limiar, thr, hold)
    if trades.empty:
        st.warning("Nenhuma entrada com esses parâmetros.")
    else:
        ret = trades["retorno_%"]
        x, y = st.columns(2)
        x.metric("Trades", len(trades))
        y.metric("Taxa de acerto", f"{(ret > 0).mean() * 100:.0f}%")
        x.metric("Retorno médio", f"{ret.mean():+.2f}%")
        y.metric(f"Média geral {hold}d", f"{base.mean():+.2f}%")
        st.caption(f"Acumulado composto: {((1 + ret / 100).prod() - 1) * 100:+.1f}%. "
                   "Amostra pequena e sem custos: use como pista, não como prova.")
        st.dataframe(trades.round(2), width="stretch")

with t6:
    st.dataframe(d.round(4).sort_index(ascending=False), width="stretch")
    st.download_button("⬇️ Baixar CSV", d.to_csv().encode("utf-8"), file_name="infraheat.csv", mime="text/csv")