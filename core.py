"""Núcleo do InfraHeat: dados, motor, regime, backtest e alertas."""
import smtplib
from email.message import EmailMessage

import numpy as np
import pandas as pd
import requests
import yfinance as yf

ATIVOS = {"BTC": "BTC-USD", "Energy": "ETH-USD", "Silicon": "RENDER-USD", "Data": "FIL-USD"}
ETFS = ["IBIT", "FBTC", "ARKB", "BITB", "GBTC", "HODL"]
PESOS = {"Energy": 0.30, "Silicon": 0.35, "Data": 0.20, "Hash": 0.15}
FUNDING_EXTREMO = 0.0003  # 0,03% por 8h


# ---------- utilidades ----------
def _limpar(s):
    s = s.dropna().copy()
    s.index = pd.to_datetime(s.index).tz_localize(None).normalize()
    return s[~s.index.duplicated()]


def _get(url, params=None):
    try:
        r = requests.get(url, params=params, timeout=15)
        r.raise_for_status()
        return r.json()
    except Exception:
        return None


def zs(s, w=None):
    if w:
        sd = s.rolling(w).std().replace(0, np.nan)
        return (s - s.rolling(w).mean()) / sd
    sd = s.std()
    return (s - s.mean()) / (sd if sd and not np.isnan(sd) else 1)


def _ultimo(s):
    s = s.dropna()
    return float(s.iloc[-1]) if len(s) else np.nan


# ---------- fontes externas ----------
def hashrate():
    """Hashrate do Bitcoin (mempool.space), diário, em EH/s."""
    j = _get("https://mempool.space/api/v1/mining/hashrate/6m")
    try:
        h = j["hashrates"]
        s = pd.Series([float(x["avgHashrate"]) / 1e18 for x in h],
                      index=pd.to_datetime([x["timestamp"] for x in h], unit="s"))
        return _limpar(s).astype("float64")
    except Exception:
        return None


def funding():
    """Funding rate do BTC perpétuo: Binance, com OKX como reserva."""
    j = _get("https://fapi.binance.com/fapi/v1/fundingRate", {"symbol": "BTCUSDT", "limit": 1000})
    try:
        t = pd.to_datetime([x["fundingTime"] for x in j], unit="ms")
        v = [float(x["fundingRate"]) for x in j]
    except Exception:
        j = _get("https://www.okx.com/api/v5/public/funding-rate-history",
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
                       progress=False, group_by="column")


# ---------- montagem ----------
def montar(etfs):
    """Retorna (df, avisos). df = None se não houver BTC."""
    raw = baixar(tuple(ATIVOS.values()) + tuple(etfs))
    close, vol = raw["Close"], raw["Volume"]
    df, aviso = pd.DataFrame(), []

    for n, tk in ATIVOS.items():
        if tk in close.columns and close[tk].notna().any():
            df[n] = _limpar(close[tk])
        else:
            aviso.append(n)
    if "BTC" not in df.columns:
        return None, aviso
    df = df.ffill().bfill()

    # Fluxo institucional: volume em dólares somado entre os ETFs
    fluxo = {tk: _limpar(close[tk] * vol[tk]) for tk in etfs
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

    h = hashrate()
    if h is not None:
        df["Hash"] = h.reindex(df.index).ffill().bfill()
    else:
        df["Hash"] = np.nan
        aviso.append("Hashrate")

    f = funding()
    if f is not None:
        df["Funding"] = f.reindex(df.index).ffill(limit=2)
    else:
        df["Funding"] = np.nan
        aviso.append("Funding")

    # Garante que tudo seja numérico (evita erro de conversão no Streamlit)
    df = df.apply(pd.to_numeric, errors="coerce").astype("float64")
    return df, aviso


# ---------- motor ----------
def motor(df, pesos, janela=14, z_window=None):
    d = df.copy()
    comp = {k: w for k, w in pesos.items() if k in d and w > 0 and d[k].notna().any()}
    tot = sum(comp.values())
    if not tot:
        raise ValueError("Nenhum componente de custo disponível.")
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
             infra=_ultimo(d["Infra_Cost"]), div=_ultimo(d["Divergencia"]),
             whale=_ultimo(d["Whale_Activity"]), funding=_ultimo(d["Funding"]))
    r["regime"] = regime(r, limiar)
    return r


# ---------- backtest ----------
def backtest(d, limiar, div_max, hold):
    """Entra no fechamento quando baleia > limiar e divergência < div_max; sai após `hold` dias.
    Trades não se sobrepõem. Compara com o retorno médio de qualquer janela de `hold` dias."""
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


# ---------- alertas ----------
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
                          data={"chat_id": chat_id, "text": texto}, timeout=15)
        return r.ok
    except Exception:
        return False


def enviar_email(host, port, user, pwd, to, assunto, texto):
    try:
        m = EmailMessage()
        m["From"], m["To"], m["Subject"] = user, to, assunto
        m.set_content(texto)
        with smtplib.SMTP_SSL(host, int(port)) as s:
            s.login(user, pwd)
            s.send_message(m)
        return True
    except Exception:
        return False