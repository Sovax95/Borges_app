import numpy as np
import pandas as pd
import streamlit as st

import core

st.set_page_config(page_title="InfraHeat 4.0 | Radar Macro", layout="wide", page_icon="🐺")
st.title("📡 InfraHeat 4.0")
st.caption("Custo de infraestrutura + fluxo de ETFs + hashrate + funding. Educacional, não é recomendação financeira.")

# ---------------- Sidebar ----------------
sb = st.sidebar
sb.header("Parâmetros")
days = sb.slider("Dias de rastreio", 30, 180, 90)
etfs = sb.multiselect("ETFs (baleias)", core.ETFS, default=["IBIT", "FBTC", "ARKB"]) or ["IBIT"]
limiar = sb.slider("Limiar de alerta de baleia (x)", 1.2, 3.0, 1.5, 0.1)
janela = sb.slider("Janela da correlação (dias)", 7, 30, 14)
sb.subheader("Pesos do Infra Cost")
pesos = {
    "Energy": sb.slider("Energia (ETH)", 0.0, 1.0, core.PESOS["Energy"], 0.05),
    "Silicon": sb.slider("Silício (RENDER)", 0.0, 1.0, core.PESOS["Silicon"], 0.05),
    "Data": sb.slider("Dados (FIL)", 0.0, 1.0, core.PESOS["Data"], 0.05),
    "Hash": sb.slider("Hashrate BTC", 0.0, 1.0, core.PESOS["Hash"], 0.05),
}


@st.cache_data(ttl=3600, show_spinner=False)
def carregar(etfs: tuple):
    return core.montar(etfs)


def segredo(k):
    try:
        return st.secrets.get(k)
    except Exception:
        return None


with st.spinner("Extraindo dados..."):
    full, aviso = carregar(tuple(etfs))

if full is None:
    st.error("Sem dados do BTC. O Yahoo pode ter bloqueado o IP, tente em alguns minutos.")
    st.stop()
if aviso:
    st.warning("Sem dados para: " + ", ".join(aviso) + ". Essas camadas ficam desativadas.")

try:
    d = core.motor(full.tail(days), pesos, janela)
except ValueError as e:
    st.error(str(e))
    st.stop()

r = core.resumo(d, limiar)
nan = np.isnan

# ---------------- Painel ----------------
a, b = st.columns(2)
a.metric("Preço BTC", f"${r['btc']:,.0f}", f"{r['ret']:+.2f}%")
b.metric("Pressão de Custo", f"{r['infra']:.2f}")
c, e = st.columns(2)
alerta = (not nan(r["whale"])) and r["whale"] > limiar
c.metric("Baleia (ETFs somados)", "n/d" if nan(r["whale"]) else f"{r['whale']:.2f}x",
         delta="ALERTA" if alerta else "Silêncio", delta_color="inverse" if alerta else "off")
e.metric("Divergência (BTC − Custo)", f"{r['div']:+.2f}")
g, h = st.columns(2)
g.metric("Funding BTC (8h)", "n/d" if nan(r["funding"]) else f"{r['funding'] * 100:.3f}%")
hs = d["Hash"].dropna()
h.metric("Hashrate 30d", "n/d" if len(hs) < 2 else f"{(hs.iloc[-1] / hs.iloc[-min(30, len(hs))] - 1) * 100:+.1f}%")

st.info(f"**Regime atual:** {r['regime']}")

t1, t2, t3, t4, t5, t6 = st.tabs(["📈 Geral", "🐋 ETFs", "🔗 Correlação", "🔔 Alertas", "🧪 Backtest", "💾 Dados"])

# ---- Geral
with t1:
    st.write("**BTC (z-score) vs Infra Cost**")
    st.line_chart(d[["BTC_Z", "Infra_Cost"]], color=["#F7931A", "#FF4B4B"])
    st.write("**Divergência** (acima de 0 = preço à frente do custo)")
    st.area_chart(d["Divergencia"], color="#8e44ad")
    if d["Funding"].notna().any():
        st.write("**Funding rate diário médio** (alavancagem do mercado)")
        st.line_chart(d["Funding"] * 100, color="#e67e22")
    if d["Hash"].notna().any():
        st.write("**Hashrate BTC**")
        st.line_chart(d["Hash"], color="#16a085")

# ---- ETFs
with t2:
    if d["Whale_Flow"].notna().any():
        st.write("**Volume financeiro somado (US$ milhões)**")
        st.bar_chart(d["Whale_Flow"] / 1e6, color="#1f77b4")
        st.write("**Anomalia somada (x média 7d)**")
        st.bar_chart(d["Whale_Activity"], color="#2980b9")
        cols = [c for c in d.columns if c.startswith("Act_")]
        if len(cols) > 1:
            st.write("**Anomalia por ETF**")
            st.line_chart(d[cols].rename(columns=lambda c: c[4:]))
    else:
        st.warning("Sem dados de ETFs.")

# ---- Correlação
with t3:
    st.write(f"**Correlação móvel ({janela}d):** retorno do BTC vs variação do Infra Cost")
    st.line_chart(d["Corr_Rolling"], color="#2ecc71")
    st.write("**Lead-lag:** o Infra Cost antecipa o BTC? (lag em dias)")
    dinfra = d["Infra_Cost"].diff()
    lags = pd.Series({f"{l}d": dinfra.shift(l).corr(d["BTC_Ret"]) for l in range(0, 11)}).dropna()
    if not lags.empty:
        st.bar_chart(lags)
        m = lags.abs().idxmax()
        st.caption(f"Maior correlação absoluta no lag {m} ({lags[m]:+.2f}). Perto de zero = relação fraca.")
    cols = [c for c in ["BTC", "Energy", "Silicon", "Data", "Hash"] if c in d.columns and d[c].notna().any()]
    st.write("**Matriz de correlação dos retornos**")
    st.dataframe(d[cols].pct_change().corr().round(2), use_container_width=True)

# ---- Alertas
with t4:
    al = d[d["Whale_Activity"] > limiar][["BTC", "Whale_Flow", "Whale_Activity", "Infra_Cost", "Divergencia"]]
    st.write(f"**{len(al)} dia(s) acima de {limiar:.1f}x** nos últimos {days} dias")
    if not al.empty:
        fut = (d["BTC"].pct_change(5).shift(-5) * 100).reindex(al.index)
        st.dataframe(al.assign(**{"BTC_5d_depois_%": fut}).sort_index(ascending=False).round(2),
                     use_container_width=True)
    st.markdown("**Enviar status agora**")
    msg = core.mensagem(r, etfs)
    st.code(msg)
    k1, k2 = st.columns(2)
    if k1.button("Telegram"):
        tk, ch = segredo("TELEGRAM_TOKEN"), segredo("TELEGRAM_CHAT_ID")
        if not (tk and ch):
            st.error("Defina TELEGRAM_TOKEN e TELEGRAM_CHAT_ID em Secrets.")
        else:
            st.success("Enviado ✅") if core.enviar_telegram(tk, ch, msg) else st.error("Falha no envio.")
    if k2.button("E-mail"):
        s = {k: segredo(k) for k in ["SMTP_HOST", "SMTP_PORT", "SMTP_USER", "SMTP_PASS", "EMAIL_TO"]}
        if not all(s.values()):
            st.error("Defina SMTP_HOST, SMTP_PORT, SMTP_USER, SMTP_PASS e EMAIL_TO em Secrets.")
        else:
            ok = core.enviar_email(s["SMTP_HOST"], s["SMTP_PORT"], s["SMTP_USER"], s["SMTP_PASS"],
                                   s["EMAIL_TO"], "InfraHeat", msg)
            st.success("Enviado ✅") if ok else st.error("Falha no envio.")
    st.caption("Alertas automáticos diários: veja o workflow do GitHub Actions (alert_bot.py).")

# ---- Backtest
with t5:
    st.write("Regra: **baleia > limiar** e **divergência < máximo** → compra no fechamento, vende após N dias.")
    hold = st.slider("Dias de holding", 3, 30, 5)
    thr = st.slider("Divergência máxima para entrar", -2.0, 0.0, -0.5, 0.1)
    bt = core.motor(full, pesos, janela, z_window=60)  # z-score móvel: sem olhar o futuro
    trades, base = core.backtest(bt, limiar, thr, hold)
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
                   "Amostra pequena e sem custos/slippage: use como pista, não como prova.")
        st.dataframe(trades.round(2), use_container_width=True)

# ---- Dados
with t6:
    st.dataframe(d.round(4).sort_index(ascending=False), use_container_width=True)
    st.download_button("⬇️ Baixar CSV", d.to_csv().encode("utf-8"), file_name="infraheat.csv", mime="text/csv")
