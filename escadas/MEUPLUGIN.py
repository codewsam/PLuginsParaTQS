# -*- coding: utf-8 -*-
import os
import sys
import json
import math
import shutil
import subprocess

try:
    from TQS import TQSUtil, TQSGeo
except Exception:
    TQSUtil = None
    TQSGeo = None


# ==============================================================================
# MOTOR DE PRE-VISUALIZACAO E CAPTURA (REAPROVEITA 100% DA GEOMETRIA + ARMACAO)
# ==============================================================================
class _PreviewSettings:
    originalColorsMode = 0


class _PreviewDraw:
    def __init__(self, dwg):
        self._dwg = dwg
        self.level = 242
        self.color = -1
        self.style = -1

    def Line(self, x1, y1, x2, y2):
        g = self._dwg.grupo_atual
        fx1, fy1, fx2, fy2 = float(x1), float(y1), float(x2), float(y2)
        self._dwg.entidades.append(("line", g, self.level, self.color, fx1, fy1, fx2, fy2))
        self._dwg._cap_linhas.append(((fx1, fy1), (fx2, fy2)))

    def Circle(self, xc, yc, r):
        g = self._dwg.grupo_atual
        self._dwg.entidades.append(("circle", g, self.level, self.color, float(xc), float(yc), float(r)))

    def Text(self, x, y, h, ang, txt):
        g = self._dwg.grupo_atual
        fx, fy = float(x), float(y)
        st = str(txt)
        self._dwg.entidades.append(("text", g, self.level, self.color, fx, fy, float(h), float(ang), st))
        self._dwg._cap_textos.append((fx, fy, st))


class _PreviewDim:
    def __init__(self, dwg):
        self._dwg = dwg

    def DimHorizontal(self, x1, y1, x2, y2, xl, yl):
        g = self._dwg.grupo_atual
        self._dwg.entidades.append(("dim_h", g, 243, -1, float(x1), float(y1), float(x2), float(y2), float(xl), float(yl)))

    def DimVertical(self, x1, y1, x2, y2, xl, yl):
        g = self._dwg.grupo_atual
        self._dwg.entidades.append(("dim_v", g, 243, -1, float(x1), float(y1), float(x2), float(y2), float(xl), float(yl)))


class _PreviewGlobalRebar:
    def __init__(self):
        self._mark = 0

    def FreeMark(self):
        self._mark += 1
        return self._mark


class _PreviewSmartRebar:
    """Mock de TQSDwg.SmartRebar para renderizar armaduras e textos reais na pre-visualizacao."""
    def __init__(self, dwg):
        self._dwg = dwg
        self.type = 1
        self.diameter = 10.0
        self.spacing = 15.0
        self.quantity = 1
        self.mark = 1
        self.cover = 2.5
        self.straightBarMainLength = 0.0
        self.straightBarLeftLength = 0.0
        self.straightBarRightLength = 0.0
        self.stirrupSectionWidth = 0.0
        self.stirrupSectionHeight = 0.0
        self.stirrupHookLength = 8.0
        self._pts = []

    def GenRebarPoint(self, px, py, *_args):
        self._pts.append((float(px), float(py)))

    def _formatar_texto(self, comp_cm):
        d_txt = f"{self.diameter:.1f}".rstrip("0").rstrip(".")
        e_txt = f"{self.spacing:.1f}".rstrip("0").rstrip(".")
        return f"{int(self.quantity)} N{int(self.mark)} Ø{d_txt} c/{e_txt} C={comp_cm:.0f}"

    def RebarLine(self, x, y, ang=0.0, scale=1.0, *args):
        g = self._dwg.grupo_atual
        ent = self._dwg.entidades
        rkey = self._dwg.proximo_rebar_id()
        rx_off, ry_off = self._dwg.obter_offset_ferro(rkey)
        cor_bar = 220  # nivel 220 = armadura
        ides = int(args[0]) if len(args) >= 1 else 0
        cor_c = args[-1] if len(args) >= 1 else -1
        dx, dy = float(x) + rx_off, float(y) + ry_off
        sc = float(scale) if scale else 1.0
        d_txt = f"{self.diameter:.1f}".rstrip("0").rstrip(".")
        rotulo = f"N{int(self.mark)} Ø{d_txt}"

        # Tipo 1: Barra generica por pontos (ICPFGN)
        if len(self._pts) >= 2:
            rad = math.radians(float(ang))
            ca, sa = math.cos(rad), math.sin(rad)
            tpts = []
            comp_tot = 0.0
            for idx, (px, py) in enumerate(self._pts):
                rx = (px * ca - py * sa) * sc + dx
                ry = (px * sa + py * ca) * sc + dy
                tpts.append((rx, ry))
                if idx > 0:
                    comp_tot += math.hypot(rx - tpts[idx - 1][0], ry - tpts[idx - 1][1])
            for i in range(len(tpts) - 1):
                ent.append(("rebar", g, cor_bar, cor_c, tpts[i][0], tpts[i][1], tpts[i + 1][0], tpts[i + 1][1], rkey, rotulo))
            if ides == 1:
                xs_p = [p[0] for p in tpts]
                ys_p = [p[1] for p in tpts]
                ent.append(("rebar_text", g, cor_bar, cor_c, (min(xs_p) + max(xs_p)) * 0.5, max(ys_p) + 5.0, self._formatar_texto(comp_tot), rkey, rotulo))
            return

        # Tipo 3: Estribo fechado (ICPSTR - escada plissada)
        if self.stirrupSectionWidth > 0.0 and self.stirrupSectionHeight > 0.0:
            cob = float(self.cover)
            w = max(2.0, float(self.stirrupSectionWidth) - 2.0 * cob)
            h = max(2.0, float(self.stirrupSectionHeight) - 2.0 * cob)
            x0 = dx + cob
            y0 = dy + cob
            x1 = x0 + w
            y1 = y0 + h
            ent.append(("rebar", g, cor_bar, cor_c, x0, y0, x1, y0, rkey, rotulo))
            ent.append(("rebar", g, cor_bar, cor_c, x1, y0, x1, y1, rkey, rotulo))
            ent.append(("rebar", g, cor_bar, cor_c, x1, y1, x0, y1, rkey, rotulo))
            ent.append(("rebar", g, cor_bar, cor_c, x0, y1, x0, y0, rkey, rotulo))
            if ides == 1:
                comp_tot = 2.0 * (w + h) + 2.0 * float(self.stirrupHookLength)
                ent.append(("rebar_text", g, cor_bar, cor_c, (x0 + x1) * 0.5, y1 + 4.5, self._formatar_texto(comp_tot), rkey, rotulo))
            return

        # Tipo 2: Barra reta com/sem dobras (ICPFRT - planta)
        if self.straightBarMainLength > 0.0:
            rad = math.radians(float(ang))
            ca, sa = math.cos(rad), math.sin(rad)
            comp = float(self.straightBarMainLength) * sc
            x2 = dx + ca * comp
            y2 = dy + sa * comp
            ent.append(("rebar", g, cor_bar, cor_c, dx, dy, x2, y2, rkey, rotulo))
            nx, ny = -sa, ca
            d_esq = float(self.straightBarLeftLength) * sc
            d_dir = float(self.straightBarRightLength) * sc
            if d_esq > 0.0:
                ent.append(("rebar", g, cor_bar, cor_c, dx, dy, dx + nx * min(d_esq, 12.0), dy + ny * min(d_esq, 12.0), rkey, rotulo))
            if d_dir > 0.0:
                ent.append(("rebar", g, cor_bar, cor_c, x2, y2, x2 + nx * min(d_dir, 12.0), y2 + ny * min(d_dir, 12.0), rkey, rotulo))
            if ides == 1:
                comp_tot = comp + d_esq + d_dir
                ent.append(("rebar_text", g, cor_bar, cor_c, (dx + x2) * 0.5 + 4.0, (dy + y2) * 0.5 + 4.0, self._formatar_texto(comp_tot), rkey, rotulo))


class _PreviewDwg:
    _is_preview = True

    def __init__(self, offsets_ferros=None):
        self.entidades = []
        self.grupo_atual = "CORTE"
        self._cap_linhas = []
        self._cap_textos = []
        self._rebar_seq = {}
        self.offsets_ferros = offsets_ferros or {}
        self.draw = _PreviewDraw(self)
        self.dim = _PreviewDim(self)
        self.settings = _PreviewSettings()
        self.globalrebar = _PreviewGlobalRebar()

    def proximo_rebar_id(self):
        g = self.grupo_atual
        n = self._rebar_seq.get(g, 0)
        self._rebar_seq[g] = n + 1
        return f"{g}:R{n}"

    def obter_offset_ferro(self, rkey):
        par = self.offsets_ferros.get(rkey, (0.0, 0.0))
        try:
            return float(par[0]), float(par[1])
        except Exception:
            return 0.0, 0.0

    def reset_captura(self):
        self._cap_linhas = []
        self._cap_textos = []

    def get_captura(self):
        return list(self._cap_linhas), list(self._cap_textos)

    def create_smart_rebar(self):
        return _PreviewSmartRebar(self)


class _OffsetSmartRebar:
    """Proxy sobre TQSDwg.SmartRebar real para aplicar offsets individuais de ferros no TQS."""
    def __init__(self, real_rebar, tee_dwg):
        object.__setattr__(self, "_real", real_rebar)
        object.__setattr__(self, "_tee", tee_dwg)

    def __getattr__(self, name):
        return getattr(self._real, name)

    def __setattr__(self, name, value):
        setattr(self._real, name, value)

    def RebarLine(self, x, y, *args):
        rkey = self._tee.proximo_rebar_id()
        rx, ry = self._tee.obter_offset_ferro(rkey)
        return self._real.RebarLine(float(x) + rx, float(y) + ry, *args)


class _TeeDraw:
    """Proxy de dwg.draw que desenha no TQS real e captura linhas/textos para armacao automatica."""
    def __init__(self, real_draw, linhas_out, textos_out):
        self._real = real_draw
        self._linhas = linhas_out
        self._textos = textos_out

    def __getattr__(self, name):
        return getattr(self._real, name)

    def __setattr__(self, name, value):
        if name in ("_real", "_linhas", "_textos"):
            object.__setattr__(self, name, value)
        else:
            setattr(self._real, name, value)

    def Line(self, x1, y1, x2, y2):
        self._linhas.append(((float(x1), float(y1)), (float(x2), float(y2))))
        return self._real.Line(x1, y1, x2, y2)

    def Circle(self, xc, yc, r):
        return self._real.Circle(xc, yc, r)

    def Text(self, x, y, h, ang, txt):
        self._textos.append((float(x), float(y), str(txt)))
        return self._real.Text(x, y, h, ang, txt)


class _TeeDwg:
    def __init__(self, real_dwg, grupo="CORTE", offsets_ferros=None):
        self._real = real_dwg
        self.grupo_atual = grupo
        self._rebar_seq = 0
        self.offsets_ferros = offsets_ferros or {}
        self.linhas = []
        self.textos = []
        self.draw = _TeeDraw(real_dwg.draw, self.linhas, self.textos)
        self.dim = real_dwg.dim
        self.settings = real_dwg.settings

    def proximo_rebar_id(self):
        n = self._rebar_seq
        self._rebar_seq += 1
        return f"{self.grupo_atual}:R{n}"

    def obter_offset_ferro(self, rkey):
        par = self.offsets_ferros.get(rkey, (0.0, 0.0))
        try:
            return float(par[0]), float(par[1])
        except Exception:
            return 0.0, 0.0

    def create_smart_rebar(self):
        from TQS import TQSDwg as _RealTQSDwg
        return _OffsetSmartRebar(_RealTQSDwg.SmartRebar(self._real), self)

    def __getattr__(self, name):
        return getattr(self._real, name)


def _localizar_pythonw():
    """Localiza pythonw.exe para abrir o dialogo em processo isolado sem conflito Tcl/Tk."""
    candidatos = []
    for base in (getattr(sys, "base_prefix", ""), getattr(sys, "exec_prefix", ""), sys.prefix):
        if base:
            candidatos.append(os.path.join(base, "pythonw.exe"))
            candidatos.append(os.path.join(base, "python.exe"))
    if sys.executable and "python" in os.path.basename(sys.executable).lower():
        dir_exe = os.path.dirname(sys.executable)
        candidatos.append(os.path.join(dir_exe, "pythonw.exe"))
        candidatos.append(sys.executable)
    for nome in ("pythonw", "python"):
        w = shutil.which(nome)
        if w and "WindowsApps" not in w:
            candidatos.append(w)
    for c in candidatos:
        if c and os.path.exists(c):
            return c
    return None


def _dados_padrao_escada():
    return {
        "num_lances": 2,
        "piso": 28.0,
        "espelho": 17.9,
        "alterar_extremos": False,
        "espelho_primeiro": 17.9,
        "espelho_ultimo": 17.9,
        "tipo_escada": "CONVENCIONAL",
        "n_degraus_1": 8,
        "n_degraus_2": 8,
        "tem_patamar_partida": True,
        "patamar_partida": 150.0,
        "patamar_intermediario_1": 120.0,
        "tem_patamar_chegada": True,
        "patamar_chegada": 150.0,
        "espessura": 15.0,
        "viga_largura": 20.0,
        "viga_altura": 40.0,
        "desenhar_planta": True,
        "gerar_tabela": True,
        "classe_agressividade": "III",
        "cobrimento_lajes": 2.0,
        "largura_lance_1": 120.0,
        "largura_lance_2": 105.5,
        "tem_vao_lances": False,
        "vao_lances": 0.0,
        # Armacao integrada (SmartRebar)
        "armar_escada": True,
        "armar_corte": True,
        "armar_planta": True,
        "bitola": 10.0,
        "espacamento": 15.0,
        "quantidade": 8,
        "cobrimento": 2.5,
        "espac_dist": 15.0,
        "bitola_planta": 8.0,
        "espacamento_planta": 15.0,
        "cobrimento_planta": 2.5,
        "ferros_por_degrau_plissada": 10,
        "com_dobra_planta": 1,
        "comp_dobra_planta": 15.0,
        "bitola_plissada": 8.0,
        "espacamento_plissada": 15.0,
        "multiplicador_plissada": 7,
        "cobrimento_plissada": 2.5,
        "espac_dist_plissada": 15.0,
        "espessura_plissada": 15.0,
        "transpasse_plissada": 15.0,
        # Offsets individuais dos blocos (cm) e ferros (cm)
        "offsets": {
            "CORTE": [0.0, 0.0],
            "PLANTA": [0.0, 0.0],
            "LANCE1": [0.0, 0.0],
            "TABELA": [0.0, 0.0],
        },
        "offsets_ferros": {},
    }


def _executar_dialogo_escada_tk():
    """
    Dialogo moderno G3 (Tkinter em processo isolado) com controles a esquerda
    e pre-visualizacao CAD 2D interativa em tempo real a direita.
    """
    import tkinter as tk
    from tkinter import ttk

    resultado = {"dados": None}
    padrao = _dados_padrao_escada()

    # Paleta G3 Engenharia
    C_BG_TOP = "#e6f2ff"
    C_WHITE = "#ffffff"
    C_CARD = "#f8fbff"
    C_SUBCARD = "#eef6ff"
    C_BORDER = "#cfe4fc"
    C_ACCENT = "#2563eb"
    C_ACCENT_DARK = "#1d4ed8"
    C_TEXT = "#0f172a"
    C_MUTED = "#475569"
    C_SUBTLE = "#64748b"
    C_CANVAS_BG = "#080c14"
    C_CANVAS_GRID = "#111927"
    C_OK = "#16a34a"
    C_WARN = "#d97706"

    root = tk.Tk()
    root.title("G3 Engenharia — Desenhar Escada")
    root.configure(bg=C_WHITE)
    root.resizable(True, True)
    try:
        root.attributes("-topmost", True)
    except Exception:
        pass

    larg_win, alt_win = 1220, 790
    sw = root.winfo_screenwidth()
    sh = root.winfo_screenheight()
    larg_win = min(larg_win, max(980, sw - 60))
    alt_win = min(alt_win, max(660, sh - 80))
    px = max(10, (sw - larg_win) // 2)
    py = max(10, (sh - alt_win) // 2)
    root.geometry(f"{larg_win}x{alt_win}+{px}+{py}")
    root.minsize(960, 640)

    # ------------------------------------------------------------------
    # VARIAVEIS DO FORMULARIO
    # ------------------------------------------------------------------
    v_tipo = tk.StringVar(value=padrao["tipo_escada"])
    v_lances = tk.IntVar(value=padrao["num_lances"])
    v_espessura = tk.StringVar(value="15")
    v_piso = tk.StringVar(value="28")
    v_espelho = tk.StringVar(value="17.9")
    v_alt_ext = tk.BooleanVar(value=False)
    v_esp_prim = tk.StringVar(value="17.9")
    v_esp_ult = tk.StringVar(value="17.9")

    v_n1 = tk.StringVar(value="8")
    v_n2 = tk.StringVar(value="8")

    v_tem_pat_part = tk.BooleanVar(value=True)
    v_pat_part = tk.StringVar(value="150")
    v_pat_int = tk.StringVar(value="120")
    v_tem_pat_cheg = tk.BooleanVar(value=True)
    v_pat_cheg = tk.StringVar(value="150")

    v_desenhar_planta = tk.BooleanVar(value=True)
    v_larg_1lance = tk.StringVar(value="100")
    v_larg_l1 = tk.StringVar(value="120")
    v_larg_l2 = tk.StringVar(value="105.5")
    v_tem_vao = tk.BooleanVar(value=False)
    v_vao = tk.StringVar(value="10")

    v_viga_larg = tk.StringVar(value="20")
    v_viga_alt = tk.StringVar(value="40")

    v_gerar_tab = tk.BooleanVar(value=True)
    v_caa = tk.StringVar(value="III")
    v_cob = tk.StringVar(value="2.0")

    # Armacao integrada (SmartRebar)
    v_armar = tk.BooleanVar(value=True)
    v_armar_corte = tk.BooleanVar(value=True)
    v_armar_planta = tk.BooleanVar(value=True)
    v_bitola = tk.StringVar(value="10.0")
    v_espac = tk.StringVar(value="15")
    v_qtd = tk.StringVar(value="8")
    v_cobr = tk.StringVar(value="2.5")
    v_espac_dist = tk.StringVar(value="15")

    v_bitola_pl = tk.StringVar(value="8.0")
    v_espac_pl = tk.StringVar(value="15")
    v_cobr_pl = tk.StringVar(value="2.5")
    v_ferros_deg = tk.StringVar(value="10")
    v_com_dobra = tk.BooleanVar(value=True)
    v_comp_dobra = tk.StringVar(value="15")

    v_bitola_pliss = tk.StringVar(value="8.0")
    v_espac_pliss = tk.StringVar(value="15")
    v_mult_pliss = tk.StringVar(value="7")
    v_cobr_pliss = tk.StringVar(value="2.5")
    v_espac_dist_pliss = tk.StringVar(value="15")

    v_filtro = tk.StringVar(value="TUDO")
    v_modo_mouse = tk.StringVar(value="NAVEGAR")  # "NAVEGAR" | "MOVER" | "MOVER_FERROS"
    v_mostrar_legenda = tk.BooleanVar(value=False)
    v_mostrar_txt_ferros = tk.BooleanVar(value=True)
    offsets_blocos = {
        "CORTE": [0.0, 0.0],
        "PLANTA": [0.0, 0.0],
        "LANCE1": [0.0, 0.0],
        "TABELA": [0.0, 0.0],
    }
    offsets_ferros = {}

    def _fval(var, default, minimo=None, maximo=None):
        try:
            val = float(str(var.get()).strip().replace(",", "."))
            if not math.isfinite(val):
                val = default
        except Exception:
            val = default
        if minimo is not None and val < minimo:
            val = minimo
        if maximo is not None and val > maximo:
            val = maximo
        return val

    def _ival(var, default, minimo=None, maximo=None):
        try:
            val = int(float(str(var.get()).strip().replace(",", ".")))
        except Exception:
            val = default
        if minimo is not None and val < minimo:
            val = minimo
        if maximo is not None and val > maximo:
            val = maximo
        return val

    def _coletar_dados(para_preview=False):
        num_lances = int(v_lances.get())
        esp_geral = _fval(v_espelho, 17.9, 5.0 if para_preview else 1.0, 40.0 if para_preview else None)
        alt_ext = bool(v_alt_ext.get())
        n1 = _ival(v_n1, 8, 2 if para_preview else 1, 60 if para_preview else None)
        n2 = _ival(v_n2, 8, 2 if para_preview else 1, 60 if para_preview else None) if num_lances >= 2 else 0
        tem_pp = bool(v_tem_pat_part.get())
        tem_pc = bool(v_tem_pat_cheg.get())
        tem_vao = bool(v_tem_vao.get()) and num_lances >= 2
        larg_l1 = (
            _fval(v_larg_1lance, 100.0, 30.0 if para_preview else 1.0)
            if num_lances == 1
            else _fval(v_larg_l1, 120.0, 30.0 if para_preview else 1.0)
        )
        larg_l2 = _fval(v_larg_l2, 105.5, 30.0 if para_preview else 1.0) if num_lances >= 2 else 0.0
        return {
            "num_lances": num_lances,
            "piso": _fval(v_piso, 28.0, 10.0 if para_preview else 1.0, 80.0 if para_preview else None),
            "espelho": esp_geral,
            "alterar_extremos": alt_ext,
            "espelho_primeiro": _fval(v_esp_prim, esp_geral, 5.0 if para_preview else 1.0) if alt_ext else esp_geral,
            "espelho_ultimo": _fval(v_esp_ult, esp_geral, 5.0 if para_preview else 1.0) if alt_ext else esp_geral,
            "tipo_escada": v_tipo.get(),
            "n_degraus_1": n1,
            "n_degraus_2": n2,
            "tem_patamar_partida": tem_pp,
            "patamar_partida": _fval(v_pat_part, 150.0, 10.0 if para_preview else 0.0) if tem_pp else 0.0,
            "patamar_intermediario_1": _fval(v_pat_int, 120.0, 20.0 if para_preview else 0.0),
            "tem_patamar_chegada": tem_pc,
            "patamar_chegada": _fval(v_pat_cheg, 150.0, 10.0 if para_preview else 0.0) if tem_pc else 0.0,
            "espessura": _fval(v_espessura, 15.0, 5.0 if para_preview else 1.0, 50.0 if para_preview else None),
            "viga_largura": _fval(v_viga_larg, 20.0, 5.0 if para_preview else 1.0),
            "viga_altura": _fval(v_viga_alt, 40.0, 10.0 if para_preview else 1.0),
            "desenhar_planta": bool(v_desenhar_planta.get()),
            "gerar_tabela": bool(v_gerar_tab.get()),
            "classe_agressividade": v_caa.get(),
            "cobrimento_lajes": _fval(v_cob, 2.0, 0.5),
            "largura_lance_1": larg_l1,
            "largura_lance_2": larg_l2,
            "tem_vao_lances": tem_vao,
            "vao_lances": _fval(v_vao, 10.0, 0.0) if tem_vao else 0.0,
            # Armacao integrada
            "armar_escada": bool(v_armar.get()),
            "armar_corte": bool(v_armar_corte.get()),
            "armar_planta": bool(v_armar_planta.get()),
            "bitola": _fval(v_bitola, 10.0, 4.2),
            "espacamento": _fval(v_espac, 15.0, 5.0),
            "quantidade": _ival(v_qtd, 8, 1),
            "cobrimento": _fval(v_cobr, 2.5, 0.5),
            "espac_dist": _fval(v_espac_dist, 15.0, 5.0),
            "tipo_escada_planta": v_tipo.get(),
            "ferros_por_degrau_plissada": _ival(v_ferros_deg, 10, 1),
            "bitola_planta": _fval(v_bitola_pl, 8.0, 4.2),
            "espacamento_planta": _fval(v_espac_pl, 15.0, 5.0),
            "cobrimento_planta": _fval(v_cobr_pl, 2.5, 0.5),
            "com_dobra_planta": 1 if v_com_dobra.get() else 0,
            "comp_dobra_planta": _fval(v_comp_dobra, 15.0, 0.0),
            "espelho_planta": esp_geral,
            "bitola_plissada": _fval(v_bitola_pliss, 8.0, 4.2),
            "espacamento_plissada": _fval(v_espac_pliss, 15.0, 5.0),
            "multiplicador_plissada": _ival(v_mult_pliss, 7, 1),
            "cobrimento_plissada": _fval(v_cobr_pliss, 2.5, 0.5),
            "espac_dist_plissada": _fval(v_espac_dist_pliss, 15.0, 5.0),
            "espessura_plissada": _fval(v_espessura, 15.0, 5.0),
            "transpasse_plissada": 15.0,
            "offsets": {k: [float(v[0]), float(v[1])] for k, v in offsets_blocos.items()},
            "offsets_ferros": {k: [float(v[0]), float(v[1])] for k, v in offsets_ferros.items()},
        }

    # ------------------------------------------------------------------
    # TOPBAR
    # ------------------------------------------------------------------
    topbar = tk.Frame(root, bg=C_BG_TOP, height=58)
    topbar.pack(fill="x", side="top")
    topbar.pack_propagate(False)
    tk.Frame(root, bg=C_BORDER, height=1).pack(fill="x", side="top")

    tb_inner = tk.Frame(topbar, bg=C_BG_TOP)
    tb_inner.pack(fill="both", expand=True, padx=18, pady=8)

    logo_box = tk.Frame(
        tb_inner, bg=C_WHITE, width=38, height=38,
        highlightthickness=1, highlightbackground=C_BORDER,
    )
    logo_box.pack(side="left", padx=(0, 12))
    logo_box.pack_propagate(False)
    _logo_img = None
    try:
        logo_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "logo_g3.png")
        if os.path.exists(logo_path):
            _img_raw = tk.PhotoImage(file=logo_path)
            fator = max(1, int(max(_img_raw.width(), _img_raw.height()) / 30))
            _logo_img = _img_raw.subsample(fator, fator) if fator > 1 else _img_raw
            tk.Label(logo_box, image=_logo_img, bg=C_WHITE).pack(expand=True)
        else:
            tk.Label(logo_box, text="G3", bg=C_WHITE, fg=C_ACCENT, font=("Segoe UI", 11, "bold")).pack(expand=True)
    except Exception:
        tk.Label(logo_box, text="G3", bg=C_WHITE, fg=C_ACCENT, font=("Segoe UI", 11, "bold")).pack(expand=True)

    tb_txt = tk.Frame(tb_inner, bg=C_BG_TOP)
    tb_txt.pack(side="left", fill="y")
    tk.Label(
        tb_txt, text="Desenhar Escada", bg=C_BG_TOP, fg=C_TEXT,
        font=("Segoe UI", 13, "bold"), anchor="w",
    ).pack(anchor="w")
    tk.Label(
        tb_txt, text="G3 Plugins  •  Corte, Planta, 1º Lance e Tabela com Pré-visualização CAD",
        bg=C_BG_TOP, fg=C_ACCENT, font=("Segoe UI", 9, "bold"), anchor="w",
    ).pack(anchor="w")

    # ------------------------------------------------------------------
    # RODAPE (PACK BOTTOM ANTES DO CONTEUDO CENTRAL)
    # ------------------------------------------------------------------
    footer = tk.Frame(root, bg=C_BG_TOP, height=54)
    footer.pack(fill="x", side="bottom")
    footer.pack_propagate(False)
    tk.Frame(root, bg=C_BORDER, height=1).pack(fill="x", side="bottom")

    ft_inner = tk.Frame(footer, bg=C_BG_TOP)
    ft_inner.pack(fill="both", expand=True, padx=18, pady=10)

    tk.Label(
        ft_inner, text="Ediglanthio Samuel Araujo Brandão",
        bg=C_BG_TOP, fg=C_SUBTLE, font=("Segoe UI", 9),
    ).pack(side="left")

    def _cancelar(_ev=None):
        resultado["dados"] = None
        root.destroy()

    def _confirmar(_ev=None):
        resultado["dados"] = _coletar_dados(para_preview=False)
        root.destroy()

    btn_gerar = tk.Button(
        ft_inner, text="Gerar Escada", command=_confirmar,
        bg=C_ACCENT, fg=C_WHITE, activebackground=C_ACCENT_DARK, activeforeground=C_WHITE,
        relief="flat", bd=0, padx=20, pady=6, cursor="hand2",
        font=("Segoe UI", 10, "bold"),
    )
    btn_gerar.pack(side="right", padx=(10, 0))

    btn_cancel = tk.Button(
        ft_inner, text="Cancelar", command=_cancelar,
        bg=C_WHITE, fg=C_MUTED, activebackground=C_SUBCARD, activeforeground=C_TEXT,
        relief="flat", bd=0, padx=16, pady=6, cursor="hand2",
        highlightthickness=1, highlightbackground=C_BORDER,
        font=("Segoe UI", 10, "bold"),
    )
    btn_cancel.pack(side="right")

    # ------------------------------------------------------------------
    # CORPO PRINCIPAL: PAINEL ESQUERDO (PARAMETROS) + DIREITO (PREVIEW CAD)
    # ------------------------------------------------------------------
    main = tk.Frame(root, bg=C_WHITE)
    main.pack(fill="both", expand=True, padx=14, pady=12)

    # --- ESQUERDA: AREA ROLAVEL DE PARAMETROS ---
    left_outer = tk.Frame(main, bg=C_WHITE, width=395)
    left_outer.pack(side="left", fill="y", padx=(0, 12))
    left_outer.pack_propagate(False)

    left_canvas = tk.Canvas(left_outer, bg=C_WHITE, highlightthickness=0, bd=0)
    left_scroll = ttk.Scrollbar(left_outer, orient="vertical", command=left_canvas.yview)
    left_inner = tk.Frame(left_canvas, bg=C_WHITE)

    left_inner.bind(
        "<Configure>",
        lambda _e: left_canvas.configure(scrollregion=left_canvas.bbox("all")),
    )
    left_win_id = left_canvas.create_window((0, 0), window=left_inner, anchor="nw")
    left_canvas.bind(
        "<Configure>",
        lambda e: left_canvas.itemconfigure(left_win_id, width=e.width),
    )
    left_canvas.configure(yscrollcommand=left_scroll.set)
    left_canvas.pack(side="left", fill="both", expand=True)
    left_scroll.pack(side="right", fill="y")

    def _scroll_left(ev):
        delta = -1 if ev.delta > 0 else 1
        left_canvas.yview_scroll(delta * 3, "units")

    left_canvas.bind("<Enter>", lambda _e: left_canvas.bind_all("<MouseWheel>", _scroll_left))
    left_canvas.bind("<Leave>", lambda _e: left_canvas.unbind_all("<MouseWheel>"))

    # Helpers de UI para cards limpos
    def _criar_card(parent, titulo):
        card = tk.Frame(
            parent, bg=C_CARD, padx=12, pady=10,
            highlightthickness=1, highlightbackground=C_BORDER,
        )
        card.pack(fill="x", pady=(0, 10), padx=(0, 6))
        tk.Label(
            card, text=titulo.upper(), bg=C_CARD, fg=C_ACCENT,
            font=("Segoe UI", 8, "bold"), anchor="w",
        ).pack(fill="x")
        tk.Frame(card, bg="#e2effe", height=1).pack(fill="x", pady=(4, 8))
        return card

    def _add_entry(parent, label_txt, var, bg=C_CARD, width=10):
        row = tk.Frame(parent, bg=bg)
        row.pack(fill="x", pady=2)
        tk.Label(row, text=label_txt, bg=bg, fg=C_TEXT, font=("Segoe UI", 9), anchor="w").pack(side="left")
        ent = tk.Entry(
            row, textvariable=var, width=width, justify="right",
            bg=C_WHITE, fg=C_TEXT, relief="flat",
            highlightthickness=1, highlightbackground="#cbd5e1", highlightcolor=C_ACCENT,
            font=("Segoe UI", 9),
        )
        ent.pack(side="right", ipady=2)
        return row, ent

    def _add_check(parent, label_txt, var, cmd=None, bg=C_CARD):
        row = tk.Frame(parent, bg=bg)
        row.pack(fill="x", pady=2)
        tk.Label(row, text=label_txt, bg=bg, fg=C_TEXT, font=("Segoe UI", 9), anchor="w").pack(side="left")
        chk = tk.Checkbutton(
            row, variable=var, command=cmd, bg=bg, activebackground=bg,
            selectcolor=C_WHITE, cursor="hand2", bd=0, highlightthickness=0,
        )
        chk.pack(side="right")
        return row, chk

    def _add_segmented(parent, label_txt, var, opcoes, on_change, bg=C_CARD):
        row = tk.Frame(parent, bg=bg)
        row.pack(fill="x", pady=3)
        tk.Label(row, text=label_txt, bg=bg, fg=C_TEXT, font=("Segoe UI", 9), anchor="w").pack(side="left")
        seg = tk.Frame(row, bg=C_BORDER, padx=1, pady=1)
        seg.pack(side="right")
        botoes = []

        def _refresh():
            atual = var.get()
            for val, b in botoes:
                ativo = (atual == val)
                b.configure(
                    bg=C_ACCENT if ativo else C_WHITE,
                    fg=C_WHITE if ativo else C_MUTED,
                )

        def _click(val):
            var.set(val)
            _refresh()
            if on_change:
                on_change()

        for txt, val in opcoes:
            b = tk.Button(
                seg, text=txt, command=lambda v=val: _click(v),
                relief="flat", bd=0, padx=10, pady=3, cursor="hand2",
                font=("Segoe UI", 8, "bold"),
            )
            b.pack(side="left")
            botoes.append((val, b))
        _refresh()
        return row, _refresh

    # --- CARD 1: CONFIGURACAO GERAL ---
    c_geral = _criar_card(left_inner, "Configuração Geral")
    _add_segmented(
        c_geral, "Tipo de Escada:", v_tipo,
        [("Normal", "CONVENCIONAL"), ("Plissada", "PLISSADA")],
        lambda: (_atualizar_visibilidade(), _agendar_preview(True)),
    )
    _add_segmented(
        c_geral, "Número de Lances:", v_lances,
        [("1 Lance", 1), ("2 Lances", 2)],
        lambda: (_atualizar_visibilidade(), _agendar_preview(True)),
    )
    _add_entry(c_geral, "Espessura da laje (cm):", v_espessura)
    _add_entry(c_geral, "Passo (cm):", v_piso)
    _add_entry(c_geral, "Espelho padrão (cm):", v_espelho)
    _add_check(c_geral, "Alterar 1º e último espelho?", v_alt_ext, cmd=lambda: (_atualizar_visibilidade(), _agendar_preview(False)))

    box_extremos = tk.Frame(
        c_geral, bg=C_SUBCARD, padx=9, pady=6,
        highlightthickness=1, highlightbackground=C_BORDER,
    )
    _add_entry(box_extremos, "Espelho 1º degrau (cm):", v_esp_prim, bg=C_SUBCARD)
    _add_entry(box_extremos, "Espelho último degrau (cm):", v_esp_ult, bg=C_SUBCARD)

    # --- CARD 2: DEGRAUS E PATAMARES ---
    c_deg = _criar_card(left_inner, "Degraus e Patamares")
    _add_entry(c_deg, "Degraus Lance 1:", v_n1)
    row_n2, _ = _add_entry(c_deg, "Degraus Lance 2:", v_n2)

    tk.Frame(c_deg, bg="#e2effe", height=1).pack(fill="x", pady=6)
    _add_check(c_deg, "Patamar de partida?", v_tem_pat_part, cmd=lambda: (_atualizar_visibilidade(), _agendar_preview(True)))
    row_pat_part, _ = _add_entry(c_deg, "Comp. patamar partida (cm):", v_pat_part)
    row_pat_int, _ = _add_entry(c_deg, "Patamar intermediário (cm):", v_pat_int)
    _add_check(c_deg, "Patamar de chegada?", v_tem_pat_cheg, cmd=lambda: (_atualizar_visibilidade(), _agendar_preview(True)))
    row_pat_cheg, _ = _add_entry(c_deg, "Comp. patamar chegada (cm):", v_pat_cheg)

    # --- CARD 3: PLANTA E VIGAS ---
    c_planta = _criar_card(left_inner, "Planta e Vigas")
    _add_check(c_planta, "Desenhar Planta da Escada?", v_desenhar_planta, cmd=lambda: (_atualizar_visibilidade(), _agendar_preview(True)))

    box_planta = tk.Frame(
        c_planta, bg=C_SUBCARD, padx=9, pady=6,
        highlightthickness=1, highlightbackground=C_BORDER,
    )
    box_planta_1 = tk.Frame(box_planta, bg=C_SUBCARD)
    _add_entry(box_planta_1, "Largura da escada (cm):", v_larg_1lance, bg=C_SUBCARD)

    box_planta_2 = tk.Frame(box_planta, bg=C_SUBCARD)
    _add_entry(box_planta_2, "Largura Lance 1 (cm):", v_larg_l1, bg=C_SUBCARD)
    _add_entry(box_planta_2, "Largura Lance 2 (cm):", v_larg_l2, bg=C_SUBCARD)
    _add_check(box_planta_2, "Tem vão entre lances?", v_tem_vao, cmd=lambda: (_atualizar_visibilidade(), _agendar_preview(False)), bg=C_SUBCARD)
    row_vao, _ = _add_entry(box_planta_2, "Vão entre lances (cm):", v_vao, bg=C_SUBCARD)

    tk.Frame(c_planta, bg="#e2effe", height=1).pack(fill="x", pady=6)
    _add_entry(c_planta, "Largura da viga (cm):", v_viga_larg)
    _add_entry(c_planta, "Altura da viga (cm):", v_viga_alt)

    # --- CARD 4: ARMACAO INTEGRADA (SMARTREBAR) ---
    BITOLAS_OPCOES = ["5.0", "6.3", "8.0", "10.0", "12.5", "16.0"]

    def _add_combo(parent, label_txt, var, valores, bg=C_SUBCARD):
        row = tk.Frame(parent, bg=bg)
        row.pack(fill="x", pady=2)
        tk.Label(row, text=label_txt, bg=bg, fg=C_TEXT, font=("Segoe UI", 9), anchor="w").pack(side="left")
        cb = ttk.Combobox(row, textvariable=var, state="readonly", width=10, values=valores)
        cb.pack(side="right")
        cb.bind("<<ComboboxSelected>>", lambda _e: _agendar_preview(False))
        return row, cb

    c_arm = _criar_card(left_inner, "Armação (SmartRebar)")
    _add_check(c_arm, "Armar escada automaticamente?", v_armar, cmd=lambda: (_atualizar_visibilidade(), _agendar_preview(False)))

    box_arm = tk.Frame(
        c_arm, bg=C_SUBCARD, padx=9, pady=6,
        highlightthickness=1, highlightbackground=C_BORDER,
    )
    _add_check(box_arm, "Armar Corte / Perfil", v_armar_corte, cmd=lambda: (_atualizar_visibilidade(), _agendar_preview(False)), bg=C_SUBCARD)
    row_chk_arm_pl, _ = _add_check(box_arm, "Armar Planta Baixa", v_armar_planta, cmd=lambda: (_atualizar_visibilidade(), _agendar_preview(False)), bg=C_SUBCARD)

    box_arm_corte_norm = tk.Frame(box_arm, bg=C_SUBCARD)
    tk.Label(box_arm_corte_norm, text="CORTE (NORMAL)", bg=C_SUBCARD, fg=C_ACCENT, font=("Segoe UI", 8, "bold"), anchor="w").pack(fill="x", pady=(6, 2))
    _add_combo(box_arm_corte_norm, "Bitola Principal (mm):", v_bitola, BITOLAS_OPCOES, bg=C_SUBCARD)
    _add_entry(box_arm_corte_norm, "Espaçamento (cm):", v_espac, bg=C_SUBCARD)
    _add_entry(box_arm_corte_norm, "Qtd. de Ferros:", v_qtd, bg=C_SUBCARD)
    _add_entry(box_arm_corte_norm, "Cobrimento (cm):", v_cobr, bg=C_SUBCARD)
    _add_entry(box_arm_corte_norm, "Espaç. Distribuição (cm):", v_espac_dist, bg=C_SUBCARD)

    box_arm_corte_pliss = tk.Frame(box_arm, bg=C_SUBCARD)
    tk.Label(box_arm_corte_pliss, text="CORTE (PLISSADA)", bg=C_SUBCARD, fg=C_ACCENT, font=("Segoe UI", 8, "bold"), anchor="w").pack(fill="x", pady=(6, 2))
    _add_combo(box_arm_corte_pliss, "Bitola Estribo (mm):", v_bitola_pliss, BITOLAS_OPCOES, bg=C_SUBCARD)
    _add_entry(box_arm_corte_pliss, "Espaçamento (cm):", v_espac_pliss, bg=C_SUBCARD)
    _add_entry(box_arm_corte_pliss, "Multiplicador/Degrau:", v_mult_pliss, bg=C_SUBCARD)
    _add_entry(box_arm_corte_pliss, "Cobrimento (cm):", v_cobr_pliss, bg=C_SUBCARD)
    _add_entry(box_arm_corte_pliss, "Espaç. Dist. Patamares:", v_espac_dist_pliss, bg=C_SUBCARD)

    box_arm_planta = tk.Frame(box_arm, bg=C_SUBCARD)
    tk.Label(box_arm_planta, text="PLANTA BAIXA", bg=C_SUBCARD, fg=C_ACCENT, font=("Segoe UI", 8, "bold"), anchor="w").pack(fill="x", pady=(6, 2))
    _add_combo(box_arm_planta, "Bitola Planta (mm):", v_bitola_pl, BITOLAS_OPCOES, bg=C_SUBCARD)
    _add_entry(box_arm_planta, "Espaçamento Planta (cm):", v_espac_pl, bg=C_SUBCARD)
    _add_entry(box_arm_planta, "Cobrimento Planta (cm):", v_cobr_pl, bg=C_SUBCARD)
    row_ferros_deg, _ = _add_entry(box_arm_planta, "Ferros por Degrau:", v_ferros_deg, bg=C_SUBCARD)
    _add_check(box_arm_planta, "Dobras nos patamares?", v_com_dobra, cmd=lambda: (_atualizar_visibilidade(), _agendar_preview(False)), bg=C_SUBCARD)
    row_comp_dobra, _ = _add_entry(box_arm_planta, "Comp. da dobra (cm):", v_comp_dobra, bg=C_SUBCARD)

    # --- CARD 5: TABELA DE CRITERIOS ---
    c_tab = _criar_card(left_inner, "Tabela de Critérios / Quantitativo")
    _add_check(c_tab, "Gerar tabela no desenho?", v_gerar_tab, cmd=lambda: (_atualizar_visibilidade(), _agendar_preview(True)))

    box_tab = tk.Frame(
        c_tab, bg=C_SUBCARD, padx=9, pady=6,
        highlightthickness=1, highlightbackground=C_BORDER,
    )
    row_caa = tk.Frame(box_tab, bg=C_SUBCARD)
    row_caa.pack(fill="x", pady=2)
    tk.Label(row_caa, text="Classe Agressividade:", bg=C_SUBCARD, fg=C_TEXT, font=("Segoe UI", 9)).pack(side="left")
    cb_caa = ttk.Combobox(
        row_caa, textvariable=v_caa, state="readonly", width=11,
        values=["I", "II", "III", "IV"],
    )
    cb_caa.pack(side="right")
    cb_caa.bind("<<ComboboxSelected>>", lambda _e: _agendar_preview(False))
    _add_entry(box_tab, "Cobrimento lajes (cm):", v_cob, bg=C_SUBCARD)

    # ------------------------------------------------------------------
    # DIREITA: PRE-VISUALIZACAO CAD 2D INTERATIVA
    # ------------------------------------------------------------------
    right_panel = tk.Frame(
        main, bg=C_CARD,
        highlightthickness=1, highlightbackground=C_BORDER,
    )
    right_panel.pack(side="right", fill="both", expand=True)

    # Barra superior da pre-visualizacao
    pv_bar = tk.Frame(right_panel, bg=C_BG_TOP, height=42)
    pv_bar.pack(fill="x", side="top")
    pv_bar.pack_propagate(False)
    tk.Frame(right_panel, bg=C_BORDER, height=1).pack(fill="x", side="top")

    pv_bar_in = tk.Frame(pv_bar, bg=C_BG_TOP)
    pv_bar_in.pack(fill="both", expand=True, padx=10, pady=6)

    tk.Label(
        pv_bar_in, text="PRÉ-VISUALIZAÇÃO", bg=C_BG_TOP, fg=C_ACCENT,
        font=("Segoe UI", 8, "bold"),
    ).pack(side="left", padx=(0, 10))

    # Pills de vista
    pills_frame = tk.Frame(pv_bar_in, bg=C_BORDER, padx=1, pady=1)
    pills_frame.pack(side="left")
    _pill_btns = {}

    def _set_filtro(nome):
        v_filtro.set(nome)
        _atualizar_pills()
        _renderizar_preview(fit=True)

    def _atualizar_pills():
        atual = v_filtro.get()
        tem_pl = bool(v_desenhar_planta.get())
        num_l = int(v_lances.get())
        for chave, btn in _pill_btns.items():
            hab = True
            if chave == "PLANTA" and not tem_pl:
                hab = False
            if chave == "LANCE1" and (not tem_pl or num_l < 2):
                hab = False
            if not hab and atual == chave:
                v_filtro.set("TUDO")
                atual = "TUDO"
            ativo = (atual == chave) and hab
            btn.configure(
                state="normal" if hab else "disabled",
                bg=C_ACCENT if ativo else C_WHITE,
                fg=C_WHITE if ativo else (C_MUTED if hab else "#94a3b8"),
            )

    for chave, rotulo in [("TUDO", "Tudo"), ("CORTE", "Corte"), ("PLANTA", "Planta"), ("LANCE1", "1º Lance")]:
        b = tk.Button(
            pills_frame, text=rotulo, command=lambda c=chave: _set_filtro(c),
            relief="flat", bd=0, padx=10, pady=3, cursor="hand2",
            font=("Segoe UI", 8, "bold"),
        )
        b.pack(side="left")
        _pill_btns[chave] = b

    # Ferramenta de mouse (Navegar vs Mover Blocos vs Mover Ferros)
    modo_frame = tk.Frame(pv_bar_in, bg=C_BORDER, padx=1, pady=1)
    modo_frame.pack(side="left", padx=(10, 0))
    _modo_btns = {}

    def _set_modo_mouse(modo):
        v_modo_mouse.set(modo)
        for k, b in _modo_btns.items():
            ativo = (k == modo)
            b.configure(
                bg=C_ACCENT if ativo else C_WHITE,
                fg=C_WHITE if ativo else C_MUTED,
            )
        canvas.configure(cursor="hand2" if modo in ("MOVER", "MOVER_FERROS") else "fleur")
        cam["hover_grupo"] = None
        cam["hover_ferro"] = None
        _redesenhar_canvas()

    for chave, rotulo in [("NAVEGAR", "Navegar"), ("MOVER", "Mover Blocos"), ("MOVER_FERROS", "Mover Ferros")]:
        b = tk.Button(
            modo_frame, text=rotulo, command=lambda c=chave: _set_modo_mouse(c),
            relief="flat", bd=0, padx=9, pady=3, cursor="hand2",
            font=("Segoe UI", 8, "bold"),
        )
        b.pack(side="left")
        _modo_btns[chave] = b

    def _resetar_posicoes():
        for k in offsets_blocos:
            offsets_blocos[k] = [0.0, 0.0]
        offsets_ferros.clear()
        _renderizar_preview(fit=True)

    # Botoes a direita: Enquadrar e Resetar Posicao
    btn_fit = tk.Button(
        pv_bar_in, text="Enquadrar", command=lambda: _fit_view(),
        bg=C_WHITE, fg=C_MUTED, activebackground=C_SUBCARD, activeforeground=C_TEXT,
        relief="flat", bd=0, padx=10, pady=3, cursor="hand2",
        highlightthickness=1, highlightbackground=C_BORDER,
        font=("Segoe UI", 8, "bold"),
    )
    btn_fit.pack(side="right")

    btn_reset = tk.Button(
        pv_bar_in, text="Resetar Posição", command=_resetar_posicoes,
        bg=C_WHITE, fg=C_MUTED, activebackground=C_SUBCARD, activeforeground=C_TEXT,
        relief="flat", bd=0, padx=10, pady=3, cursor="hand2",
        highlightthickness=1, highlightbackground=C_BORDER,
        font=("Segoe UI", 8, "bold"),
    )
    btn_reset.pack(side="right", padx=(0, 6))

    # Canvas CAD escuro (sem barra de textos inferior)
    canvas = tk.Canvas(right_panel, bg=C_CANVAS_BG, highlightthickness=0, bd=0, cursor="fleur")
    canvas.pack(fill="both", expand=True)

    # Painel flutuante de FILTROS no cantinho inferior esquerdo do canvas
    filtro_box = tk.Frame(
        canvas, bg="#0f172a", padx=10, pady=7,
        highlightthickness=1, highlightbackground="#1e293b",
    )
    filtro_box.place(relx=0.0, rely=1.0, x=12, y=-12, anchor="sw")

    tk.Label(
        filtro_box, text="FILTROS", bg="#0f172a", fg="#64748b",
        font=("Segoe UI", 7, "bold"), anchor="w",
    ).pack(fill="x", pady=(0, 3))

    tk.Checkbutton(
        filtro_box, text="Setas / Legenda", variable=v_mostrar_legenda,
        command=lambda: _redesenhar_canvas(),
        bg="#0f172a", fg="#e2e8f0", activebackground="#0f172a", activeforeground="#ffffff",
        selectcolor="#1e293b", cursor="hand2", bd=0, highlightthickness=0,
        font=("Segoe UI", 8, "bold"), anchor="w",
    ).pack(fill="x", pady=1)

    tk.Checkbutton(
        filtro_box, text="Texto dos Ferros", variable=v_mostrar_txt_ferros,
        command=lambda: _redesenhar_canvas(),
        bg="#0f172a", fg="#e2e8f0", activebackground="#0f172a", activeforeground="#ffffff",
        selectcolor="#1e293b", cursor="hand2", bd=0, highlightthickness=0,
        font=("Segoe UI", 8, "bold"), anchor="w",
    ).pack(fill="x", pady=1)

    # Estado da camera do preview e movimentacao de blocos / ferros
    cam = {
        "scale": 1.0,
        "ox": 0.0,
        "oy": 0.0,
        "bbox": (0.0, 0.0, 100.0, 100.0),
        "bboxes_grupos": {},
        "bboxes_ferros": {},
        "rotulos_ferros": {},
        "entidades": [],
        "dados_atuais": None,
        "drag": None,
        "drag_bloco": None,
        "drag_ferro": None,
        "hover_grupo": None,
        "hover_ferro": None,
        "after_id": None,
        "needs_fit": True,
    }

    _ROTULOS_GRUPOS = {
        "CORTE": "Corte Principal",
        "PLANTA": "Planta Baixa",
        "LANCE1": "1º Lance (Corte A-A)",
        "TABELA": "Tabela",
    }

    def _cor_entidade(tipo, nivel, cor):
        if tipo in ("rebar", "rebar_text"):
            if cor == 4:
                return "#38bdf8"  # Estribo / barra ciano
            return "#fb923c"      # Armadura laranja vivo
        if cor == 1:
            return "#ef4444"      # Vermelho TQS (distribuicao)
        if cor == 2:
            return "#facc15"      # Amarelo TQS
        if cor == 4:
            return "#38bdf8"      # Ciano TQS
        if cor == 6:
            return "#e879f9"      # Magenta TQS
        if cor == 7:
            return "#f8fafc"      # Branco
        if nivel == 220:
            return "#fb923c"      # Armacao
        if nivel == 241:
            return "#38bdf8"      # Ciano/azul (Lance 1 / fluxo)
        if nivel == 242:
            return "#22c55e"      # Verde forma (Lance 2 / Planta)
        if nivel == 245:
            return "#facc15"      # Amarelo titulos
        if nivel == 255:
            return "#94a3b8"      # Cinza claro
        return "#60a5fa"          # Azul claro (cotas / nivel 243)

    def _w2s(wx, wy):
        return (wx * cam["scale"] + cam["ox"], -wy * cam["scale"] + cam["oy"])

    def _s2w(sx, sy):
        sc = cam["scale"]
        return ((sx - cam["ox"]) / sc, (cam["oy"] - sy) / sc)

    def _calcular_bboxes(entidades):
        xs_all, ys_all = [], []
        por_grupo = {}
        por_ferro = {}
        rotulos_f = {}
        for ent in entidades:
            tipo, grp = ent[0], ent[1]
            ex, ey = [], []
            if tipo in ("line", "rebar"):
                ex.extend((ent[4], ent[6]))
                ey.extend((ent[5], ent[7]))
                if tipo == "rebar" and len(ent) >= 10:
                    rk, rot = ent[8], ent[9]
                    f_acc = por_ferro.setdefault(rk, [[], []])
                    f_acc[0].extend(ex)
                    f_acc[1].extend(ey)
                    rotulos_f[rk] = rot
            elif tipo == "rebar_text":
                tx, ty, txt, rk, rot = ent[4], ent[5], ent[6], ent[7], ent[8]
                ex.extend((tx - len(txt) * 2.2, tx + len(txt) * 2.2))
                ey.extend((ty - 4.0, ty + 6.0))
                f_acc = por_ferro.setdefault(rk, [[], []])
                f_acc[0].extend(ex)
                f_acc[1].extend(ey)
                rotulos_f[rk] = rot
            elif tipo == "circle":
                xc, yc, r = ent[4], ent[5], ent[6]
                ex.extend((xc - r, xc + r))
                ey.extend((yc - r, yc + r))
            elif tipo == "text":
                x, y, h, _, txt = ent[4], ent[5], ent[6], ent[7], ent[8]
                ex.extend((x, x + len(txt) * h * 0.65))
                ey.extend((y, y + h))
            elif tipo in ("dim_h", "dim_v"):
                ex.extend((ent[4], ent[6], ent[8]))
                ey.extend((ent[5], ent[7], ent[9]))
            if ex:
                xs_all.extend(ex)
                ys_all.extend(ey)
                g_acc = por_grupo.setdefault(grp, [[], []])
                g_acc[0].extend(ex)
                g_acc[1].extend(ey)
        bbox_total = (min(xs_all), min(ys_all), max(xs_all), max(ys_all)) if xs_all else (0.0, 0.0, 100.0, 100.0)
        bboxes_g = {
            g: (min(gxy[0]), min(gxy[1]), max(gxy[0]), max(gxy[1]))
            for g, gxy in por_grupo.items() if gxy[0]
        }
        bboxes_f = {
            rk: (min(fxy[0]), min(fxy[1]), max(fxy[0]), max(fxy[1]))
            for rk, fxy in por_ferro.items() if fxy[0]
        }
        return bbox_total, bboxes_g, bboxes_f, rotulos_f

    def _gerar_setas_legenda(dados, filtro):
        """Gera anotacoes (px, py, tx, ty, texto) apontando cada parte da escada."""
        if not dados:
            return []
        setas = []
        num_l = int(dados.get("num_lances", 2))
        piso = float(dados["piso"])
        esp = float(dados["espelho"])
        esp_p = float(dados.get("espelho_primeiro", esp)) if dados.get("alterar_extremos") else esp
        esp_u = float(dados.get("espelho_ultimo", esp)) if dados.get("alterar_extremos") else esp
        espess = float(dados["espessura"])
        n1 = int(dados["n_degraus_1"])
        n2 = int(dados.get("n_degraus_2", 0)) if num_l >= 2 else 0
        v_larg = float(dados["viga_largura"])
        v_alt = float(dados["viga_altura"])
        tem_pp = bool(dados.get("tem_patamar_partida", True))
        pat_p = float(dados.get("patamar_partida", 150.0)) if tem_pp else 0.0
        pat_i = float(dados.get("patamar_intermediario_1", 120.0))
        tem_pc = bool(dados.get("tem_patamar_chegada", True))
        pat_c = float(dados.get("patamar_chegada", 150.0)) if tem_pc else 0.0

        drag_b = cam["drag_bloco"]
        drag_grp = drag_b["grupo"] if drag_b else None
        drag_dx = drag_b["ddx"] if drag_b else 0.0
        drag_dy = drag_b["ddy"] if drag_b else 0.0

        def _off_vis(g):
            bx, by = offsets_blocos.get(g, [0.0, 0.0])
            if g == drag_grp:
                return bx + drag_dx, by + drag_dy
            return bx, by

        if filtro in ("TUDO", "CORTE"):
            ox, oy = _off_vis("CORTE")
            y_topo_l1 = oy + esp_p + (n1 - 1) * esp
            x_fim_l1 = ox + (n1 - 1) * piso
            # Passo
            idx_p = min(1, max(0, n1 - 2))
            px_piso = ox + (idx_p + 0.5) * piso
            py_piso = oy + esp_p + idx_p * esp
            setas.append((px_piso, py_piso, px_piso - 42.0, py_piso + 42.0, f"Passo: {piso:g} cm"))
            # Espelho
            px_esp = ox
            py_esp = oy + esp_p * 0.5
            setas.append((px_esp, py_esp, px_esp - 55.0, py_esp + 28.0, f"Espelho: {esp:g} cm"))
            # Espessura da laje
            mid_i = max(1, n1 // 2)
            px_e = ox + mid_i * piso
            py_e = oy + esp_p + (mid_i - 1) * esp - espess * 0.7
            setas.append((px_e, py_e, px_e + 48.0, py_e - 42.0, f"Espessura: {espess:g} cm"))
            # Viga de partida
            x_viga = ox - pat_p - v_larg * 0.5
            y_viga = oy - v_alt
            setas.append((x_viga, y_viga, x_viga - 30.0, y_viga - 38.0, f"Viga: {v_larg:g}×{v_alt:g} cm"))
            # Patamar de partida
            if tem_pp and pat_p > 0:
                setas.append((ox - pat_p * 0.5, oy, ox - pat_p * 0.5 - 20.0, oy + 46.0, f"Patamar Partida: {pat_p:g} cm"))
            # Patamar intermediario (2 lances)
            if num_l >= 2:
                setas.append((x_fim_l1 + pat_i * 0.5, y_topo_l1, x_fim_l1 + pat_i * 0.5 + 32.0, y_topo_l1 + 42.0, f"Patamar Interm.: {pat_i:g} cm"))
                if tem_pc and pat_c > 0:
                    y_topo_l2 = y_topo_l1 + (max(n2 - 1, 0) * esp) + (esp_u if n2 >= 1 else 0.0)
                    x_topo_l2 = x_fim_l1 - max(n2 - 1, 0) * piso
                    setas.append((x_topo_l2 - pat_c * 0.5, y_topo_l2, x_topo_l2 - pat_c * 0.5 - 15.0, y_topo_l2 + 38.0, f"Patamar Chegada: {pat_c:g} cm"))
            elif tem_pc and pat_c > 0:
                setas.append((x_fim_l1 + pat_c * 0.5, y_topo_l1, x_fim_l1 + pat_c * 0.5 + 25.0, y_topo_l1 + 38.0, f"Patamar Chegada: {pat_c:g} cm"))

        if dados.get("desenhar_planta", True) and filtro in ("TUDO", "PLANTA"):
            ox, oy = _off_vis("PLANTA")
            larg1 = float(dados.get("largura_lance_1", 120.0))
            larg2 = float(dados.get("largura_lance_2", 105.5))
            vao = float(dados.get("vao_lances", 0.0)) if num_l >= 2 else 0.0
            y_pl_top = oy - (v_alt + 370.0)
            if num_l == 1:
                y_mid = y_pl_top - larg1 * 0.5
                setas.append((ox, y_mid, ox - 70.0, y_mid, f"Largura: {larg1:g} cm"))
            else:
                larg_tot = larg1 + vao + larg2
                y_min_int = y_pl_top - larg_tot
                y_l1_m = y_min_int + larg1 * 0.5
                y_l2_m = y_min_int + larg1 + vao + larg2 * 0.5
                x_esq = ox - max(pat_p, pat_c) - v_larg
                setas.append((x_esq, y_l1_m, x_esq - 58.0, y_l1_m - 18.0, f"Larg. Lance 1: {larg1:g} cm"))
                setas.append((x_esq, y_l2_m, x_esq - 58.0, y_l2_m + 18.0, f"Larg. Lance 2: {larg2:g} cm"))
                if vao > 0:
                    y_vao = y_min_int + larg1 + vao * 0.5
                    setas.append((ox + piso, y_vao, x_esq - 58.0, y_vao, f"Vão: {vao:g} cm"))
        return setas

    def _fit_view():
        w = max(canvas.winfo_width(), 200)
        h = max(canvas.winfo_height(), 200)
        xmin, ymin, xmax, ymax = cam["bbox"]
        dx = max(xmax - xmin, 10.0)
        dy = max(ymax - ymin, 10.0)
        pad = 34.0
        scale = min((w - 2 * pad) / dx, (h - 2 * pad) / dy)
        scale = max(0.05, min(scale, 25.0))
        cam["scale"] = scale
        cx = (xmin + xmax) * 0.5
        cy = (ymin + ymax) * 0.5
        cam["ox"] = w * 0.5 - cx * scale
        cam["oy"] = h * 0.5 + cy * scale
        cam["needs_fit"] = False
        _redesenhar_canvas()

    def _redesenhar_canvas():
        canvas.delete("all")
        w = max(canvas.winfo_width(), 200)
        h = max(canvas.winfo_height(), 200)
        sc = cam["scale"]

        # Grade sutil de engenharia (multiplos de 50 ou 100 cm)
        passo_cm = 50.0 if sc >= 0.6 else (100.0 if sc >= 0.25 else 200.0)
        passo_px = passo_cm * sc
        if passo_px >= 18.0:
            x0_w = (0.0 - cam["ox"]) / sc
            x1_w = (w - cam["ox"]) / sc
            y0_w = (cam["oy"] - h) / sc
            y1_w = cam["oy"] / sc
            gx = math.floor(x0_w / passo_cm) * passo_cm
            while gx <= x1_w:
                sx, _ = _w2s(gx, 0.0)
                canvas.create_line(sx, 0, sx, h, fill=C_CANVAS_GRID, width=1)
                gx += passo_cm
            gy = math.floor(y0_w / passo_cm) * passo_cm
            while gy <= y1_w:
                _, sy = _w2s(0.0, gy)
                canvas.create_line(0, sy, w, sy, fill=C_CANVAS_GRID, width=1)
                gy += passo_cm

        drag_b = cam["drag_bloco"]
        drag_grp = drag_b["grupo"] if drag_b else None
        drag_dx = drag_b["ddx"] if drag_b else 0.0
        drag_dy = drag_b["ddy"] if drag_b else 0.0

        drag_f = cam["drag_ferro"]
        drag_rkey = drag_f["rkey"] if drag_f else None
        drag_fdx = drag_f["ddx"] if drag_f else 0.0
        drag_fdy = drag_f["ddy"] if drag_f else 0.0

        mostrar_txt_f = bool(v_mostrar_txt_ferros.get())

        # Desenhar todas as entidades registradas
        for ent in cam["entidades"]:
            tipo, grp, nivel, cor_i = ent[0], ent[1], ent[2], ent[3]
            ox_g = drag_dx if grp == drag_grp else 0.0
            oy_g = drag_dy if grp == drag_grp else 0.0
            if tipo in ("rebar", "rebar_text"):
                rk = ent[8] if tipo == "rebar" else ent[7]
                if rk == drag_rkey:
                    ox_g += drag_fdx
                    oy_g += drag_fdy
            cor = _cor_entidade(tipo, nivel, cor_i)

            if tipo in ("line", "rebar"):
                x1, y1 = _w2s(ent[4] + ox_g, ent[5] + oy_g)
                x2, y2 = _w2s(ent[6] + ox_g, ent[7] + oy_g)
                larg = 1.8 if tipo == "rebar" else (1.5 if nivel in (241, 242) else 1.0)
                canvas.create_line(x1, y1, x2, y2, fill=cor, width=larg)
            elif tipo == "rebar_text":
                if not mostrar_txt_f:
                    continue
                sx, sy = _w2s(ent[4] + ox_g, ent[5] + oy_g)
                fsize = max(7, min(11, int(round(sc * 8.0))))
                canvas.create_text(
                    sx, sy, text=ent[6], fill="#fde68a", anchor="s",
                    font=("Consolas", fsize, "bold"),
                )
            elif tipo == "circle":
                xc, yc = _w2s(ent[4] + ox_g, ent[5] + oy_g)
                rp = max(1.2, ent[6] * sc)
                if nivel == 220:
                    canvas.create_oval(xc - rp, yc - rp, xc + rp, yc + rp, outline=cor, fill=cor, width=1.0)
                else:
                    canvas.create_oval(xc - rp, yc - rp, xc + rp, yc + rp, outline=cor, width=1.2)
            elif tipo == "text":
                x, y, ht, _, txt = ent[4] + ox_g, ent[5] + oy_g, ent[6], ent[7], ent[8]
                px_h = ht * sc
                if px_h < 4.0:
                    continue
                sx, sy = _w2s(x, y)
                fsize = max(6, min(22, int(round(px_h * 0.92))))
                canvas.create_text(
                    sx, sy, text=txt, fill=cor, anchor="sw",
                    font=("Consolas", fsize),
                )
            elif tipo == "dim_h":
                x1, y1, x2, y2, _, yl = ent[4] + ox_g, ent[5] + oy_g, ent[6] + ox_g, ent[7] + oy_g, ent[8] + ox_g, ent[9] + oy_g
                sx1, sy1 = _w2s(x1, y1)
                sx2, sy2 = _w2s(x2, y2)
                _, syl = _w2s(x1, yl)
                canvas.create_line(sx1, sy1, sx1, syl, fill="#334155", width=1)
                canvas.create_line(sx2, sy2, sx2, syl, fill="#334155", width=1)
                canvas.create_line(sx1, syl, sx2, syl, fill="#60a5fa", width=1)
                tk_r = 2.5
                canvas.create_line(sx1 - tk_r, syl + tk_r, sx1 + tk_r, syl - tk_r, fill="#93c5fd", width=1.2)
                canvas.create_line(sx2 - tk_r, syl + tk_r, sx2 + tk_r, syl - tk_r, fill="#93c5fd", width=1.2)
                dist = abs(x2 - x1)
                if abs(sx2 - sx1) >= 16.0:
                    txt_d = f"{dist:.0f}" if abs(dist - round(dist)) < 0.05 else f"{dist:.1f}"
                    fsize = max(6, min(10, int(round(sc * 6.5))))
                    canvas.create_text(
                        (sx1 + sx2) * 0.5, syl - 2, text=txt_d, fill="#bae6fd",
                        anchor="s", font=("Consolas", fsize),
                    )
            elif tipo == "dim_v":
                x1, y1, x2, y2, xl, _ = ent[4] + ox_g, ent[5] + oy_g, ent[6] + ox_g, ent[7] + oy_g, ent[8] + ox_g, ent[9] + oy_g
                sx1, sy1 = _w2s(x1, y1)
                sx2, sy2 = _w2s(x2, y2)
                sxl, _ = _w2s(xl, y1)
                canvas.create_line(sx1, sy1, sxl, sy1, fill="#334155", width=1)
                canvas.create_line(sx2, sy2, sxl, sy2, fill="#334155", width=1)
                canvas.create_line(sxl, sy1, sxl, sy2, fill="#60a5fa", width=1)
                tk_r = 2.5
                canvas.create_line(sxl - tk_r, sy1 + tk_r, sxl + tk_r, sy1 - tk_r, fill="#93c5fd", width=1.2)
                canvas.create_line(sxl - tk_r, sy2 + tk_r, sxl + tk_r, sy2 - tk_r, fill="#93c5fd", width=1.2)
                dist = abs(y2 - y1)
                if abs(sy2 - sy1) >= 14.0:
                    txt_d = f"{dist:.0f}" if abs(dist - round(dist)) < 0.05 else f"{dist:.1f}"
                    fsize = max(6, min(10, int(round(sc * 6.5))))
                    canvas.create_text(
                        sxl + 3, (sy1 + sy2) * 0.5, text=txt_d, fill="#bae6fd",
                        anchor="w", font=("Consolas", fsize),
                    )

        # Setas / Legenda explicativa (Piso, Espelho, Espessura, Patamares, Vigas, Larguras)
        if v_mostrar_legenda.get() and cam["dados_atuais"]:
            for px, py, tx, ty, rotulo in _gerar_setas_legenda(cam["dados_atuais"], v_filtro.get()):
                spx, spy = _w2s(px, py)
                stx, sty = _w2s(tx, ty)
                canvas.create_line(
                    stx, sty, spx, spy,
                    fill="#38bdf8", width=1.3, arrow=tk.LAST, arrowshape=(8, 10, 3),
                )
                tid = canvas.create_text(
                    stx, sty, text=f" {rotulo} ", fill="#f8fafc",
                    font=("Segoe UI", 8, "bold"),
                    anchor="e" if stx < spx else "w",
                )
                bb = canvas.bbox(tid)
                if bb:
                    rid = canvas.create_rectangle(
                        bb[0] - 3, bb[1] - 2, bb[2] + 3, bb[3] + 2,
                        fill="#0f172a", outline="#38bdf8", width=1,
                    )
                    canvas.tag_lower(rid, tid)

        # Destaque visual do bloco em hover/arraste no modo MOVER
        if v_modo_mouse.get() == "MOVER":
            alvo = drag_grp or cam["hover_grupo"]
            if alvo and alvo in cam["bboxes_grupos"]:
                gx1, gy1, gx2, gy2 = cam["bboxes_grupos"][alvo]
                ox_g = drag_dx if alvo == drag_grp else 0.0
                oy_g = drag_dy if alvo == drag_grp else 0.0
                sx1, sy2 = _w2s(gx1 + ox_g, gy1 + oy_g)
                sx2, sy1 = _w2s(gx2 + ox_g, gy2 + oy_g)
                pad_h = 8
                canvas.create_rectangle(
                    sx1 - pad_h, sy1 - pad_h, sx2 + pad_h, sy2 + pad_h,
                    outline="#60a5fa", width=1.5, dash=(5, 4),
                )
                lbl = _ROTULOS_GRUPOS.get(alvo, alvo)
                canvas.create_text(
                    sx1 - pad_h + 4, sy1 - pad_h - 4,
                    text=f"✥ {lbl}", fill="#93c5fd", anchor="sw",
                    font=("Segoe UI", 8, "bold"),
                )

        # Destaque visual de ferro individual em hover/arraste no modo MOVER_FERROS
        if v_modo_mouse.get() == "MOVER_FERROS":
            alvo_f = drag_rkey or cam["hover_ferro"]
            if alvo_f and alvo_f in cam["bboxes_ferros"]:
                fx1, fy1, fx2, fy2 = cam["bboxes_ferros"][alvo_f]
                ox_f = drag_fdx if alvo_f == drag_rkey else 0.0
                oy_f = drag_fdy if alvo_f == drag_rkey else 0.0
                sx1, sy2 = _w2s(fx1 + ox_f, fy1 + oy_f)
                sx2, sy1 = _w2s(fx2 + ox_f, fy2 + oy_f)
                pad_h = 6
                canvas.create_rectangle(
                    sx1 - pad_h, sy1 - pad_h, sx2 + pad_h, sy2 + pad_h,
                    outline="#fb923c", width=1.5, dash=(4, 3),
                )
                lbl_f = cam["rotulos_ferros"].get(alvo_f, alvo_f)
                canvas.create_text(
                    sx1 - pad_h + 3, sy1 - pad_h - 3,
                    text=f"✥ Ferro {lbl_f}", fill="#fdba74", anchor="sw",
                    font=("Segoe UI", 8, "bold"),
                )

    def _grupo_no_ponto(sx, sy):
        wx, wy = _s2w(sx, sy)
        marg = 12.0 / max(cam["scale"], 0.05)
        melhor = None
        menor_area = float("inf")
        for g, (x1, y1, x2, y2) in cam["bboxes_grupos"].items():
            if (x1 - marg) <= wx <= (x2 + marg) and (y1 - marg) <= wy <= (y2 + marg):
                area = (x2 - x1) * (y2 - y1)
                if area < menor_area:
                    menor_area = area
                    melhor = g
        return melhor

    def _ferro_no_ponto(sx, sy):
        wx, wy = _s2w(sx, sy)
        marg = 10.0 / max(cam["scale"], 0.05)
        melhor = None
        menor_area = float("inf")
        for rk, (x1, y1, x2, y2) in cam["bboxes_ferros"].items():
            if (x1 - marg) <= wx <= (x2 + marg) and (y1 - marg) <= wy <= (y2 + marg):
                area = max(1.0, (x2 - x1)) * max(1.0, (y2 - y1))
                if area < menor_area:
                    menor_area = area
                    melhor = rk
        return melhor

    def _renderizar_preview(fit=False):
        dados = _coletar_dados(para_preview=True)
        cam["dados_atuais"] = dados
        _atualizar_pills()
        pdwg = _PreviewDwg(offsets_ferros=offsets_ferros)
        try:
            desenhar_escada_completa(pdwg, 0.0, 0.0, dados, filtro=v_filtro.get())
        except Exception:
            pass
        cam["entidades"] = pdwg.entidades
        cam["bbox"], cam["bboxes_grupos"], cam["bboxes_ferros"], cam["rotulos_ferros"] = _calcular_bboxes(pdwg.entidades)
        if fit or cam["needs_fit"]:
            _fit_view()
        else:
            _redesenhar_canvas()

    def _agendar_preview(fit=False):
        if fit:
            cam["needs_fit"] = True
        if cam["after_id"] is not None:
            try:
                root.after_cancel(cam["after_id"])
            except Exception:
                pass
        cam["after_id"] = root.after(70, lambda: _renderizar_preview(fit=cam["needs_fit"]))

    # Interacoes do Canvas (Zoom no cursor, Pan, Mover Blocos e Mover Ferros)
    def _on_wheel(ev):
        fator = 1.15 if ev.delta > 0 else (1.0 / 1.15)
        novo = max(0.05, min(cam["scale"] * fator, 35.0))
        f_real = novo / cam["scale"]
        cam["ox"] = ev.x - (ev.x - cam["ox"]) * f_real
        cam["oy"] = ev.y - (ev.y - cam["oy"]) * f_real
        cam["scale"] = novo
        _redesenhar_canvas()

    def _on_motion(ev):
        modo = v_modo_mouse.get()
        if modo == "MOVER" and cam["drag_bloco"] is None:
            g = _grupo_no_ponto(ev.x, ev.y)
            if g != cam["hover_grupo"]:
                cam["hover_grupo"] = g
                canvas.configure(cursor="fleur" if g else "hand2")
                _redesenhar_canvas()
        elif modo == "MOVER_FERROS" and cam["drag_ferro"] is None:
            rk = _ferro_no_ponto(ev.x, ev.y)
            if rk != cam["hover_ferro"]:
                cam["hover_ferro"] = rk
                canvas.configure(cursor="fleur" if rk else "hand2")
                _redesenhar_canvas()

    def _on_left_press(ev):
        modo = v_modo_mouse.get()
        if modo == "MOVER":
            g = _grupo_no_ponto(ev.x, ev.y)
            if g:
                wx, wy = _s2w(ev.x, ev.y)
                cam["drag_bloco"] = {"grupo": g, "wx0": wx, "wy0": wy, "ddx": 0.0, "ddy": 0.0}
                return
        elif modo == "MOVER_FERROS":
            rk = _ferro_no_ponto(ev.x, ev.y)
            if rk:
                wx, wy = _s2w(ev.x, ev.y)
                cam["drag_ferro"] = {"rkey": rk, "wx0": wx, "wy0": wy, "ddx": 0.0, "ddy": 0.0}
                return
        cam["drag"] = (ev.x, ev.y, cam["ox"], cam["oy"])

    def _on_left_move(ev):
        if cam["drag_bloco"] is not None:
            wx, wy = _s2w(ev.x, ev.y)
            cam["drag_bloco"]["ddx"] = round(wx - cam["drag_bloco"]["wx0"], 1)
            cam["drag_bloco"]["ddy"] = round(wy - cam["drag_bloco"]["wy0"], 1)
            _redesenhar_canvas()
            return
        if cam["drag_ferro"] is not None:
            wx, wy = _s2w(ev.x, ev.y)
            cam["drag_ferro"]["ddx"] = round(wx - cam["drag_ferro"]["wx0"], 1)
            cam["drag_ferro"]["ddy"] = round(wy - cam["drag_ferro"]["wy0"], 1)
            _redesenhar_canvas()
            return
        if cam["drag"] is None:
            return
        x0, y0, ox0, oy0 = cam["drag"]
        cam["ox"] = ox0 + (ev.x - x0)
        cam["oy"] = oy0 + (ev.y - y0)
        _redesenhar_canvas()

    def _on_left_release(_ev):
        if cam["drag_bloco"] is not None:
            db = cam["drag_bloco"]
            g = db["grupo"]
            offsets_blocos[g][0] = round(offsets_blocos[g][0] + db["ddx"], 1)
            offsets_blocos[g][1] = round(offsets_blocos[g][1] + db["ddy"], 1)
            cam["drag_bloco"] = None
            _renderizar_preview(fit=False)
            return
        if cam["drag_ferro"] is not None:
            df = cam["drag_ferro"]
            rk = df["rkey"]
            ant = offsets_ferros.get(rk, [0.0, 0.0])
            offsets_ferros[rk] = [round(ant[0] + df["ddx"], 1), round(ant[1] + df["ddy"], 1)]
            cam["drag_ferro"] = None
            _renderizar_preview(fit=False)
            return
        cam["drag"] = None

    def _on_pan_start(ev):
        cam["drag"] = (ev.x, ev.y, cam["ox"], cam["oy"])

    def _on_pan_move(ev):
        if cam["drag"] is None:
            return
        x0, y0, ox0, oy0 = cam["drag"]
        cam["ox"] = ox0 + (ev.x - x0)
        cam["oy"] = oy0 + (ev.y - y0)
        _redesenhar_canvas()

    def _on_pan_end(_ev):
        cam["drag"] = None

    canvas.bind("<MouseWheel>", _on_wheel)
    canvas.bind("<Motion>", _on_motion)
    canvas.bind("<ButtonPress-1>", _on_left_press)
    canvas.bind("<B1-Motion>", _on_left_move)
    canvas.bind("<ButtonRelease-1>", _on_left_release)
    canvas.bind("<ButtonPress-2>", _on_pan_start)
    canvas.bind("<B2-Motion>", _on_pan_move)
    canvas.bind("<ButtonRelease-2>", _on_pan_end)
    canvas.bind("<ButtonPress-3>", _on_pan_start)
    canvas.bind("<B3-Motion>", _on_pan_move)
    canvas.bind("<ButtonRelease-3>", _on_pan_end)
    canvas.bind("<Double-Button-1>", lambda _e: _fit_view())
    canvas.bind("<Configure>", lambda _e: _fit_view() if cam["needs_fit"] else _redesenhar_canvas())

    _set_modo_mouse("NAVEGAR")

    # Visibilidade condicional dos campos
    def _atualizar_visibilidade():
        num_l = int(v_lances.get())
        if v_alt_ext.get():
            box_extremos.pack(fill="x", pady=(6, 2))
        else:
            box_extremos.pack_forget()

        if num_l >= 2:
            row_n2.pack(fill="x", pady=2)
            row_pat_int.pack(fill="x", pady=2)
        else:
            row_n2.pack_forget()
            row_pat_int.pack_forget()

        if v_tem_pat_part.get():
            row_pat_part.pack(fill="x", pady=2)
        else:
            row_pat_part.pack_forget()

        if v_tem_pat_cheg.get():
            row_pat_cheg.pack(fill="x", pady=2)
        else:
            row_pat_cheg.pack_forget()

        if v_desenhar_planta.get():
            box_planta.pack(fill="x", pady=(6, 2))
            if num_l == 1:
                box_planta_2.pack_forget()
                box_planta_1.pack(fill="x")
            else:
                box_planta_1.pack_forget()
                box_planta_2.pack(fill="x")
                if v_tem_vao.get():
                    row_vao.pack(fill="x", pady=2)
                else:
                    row_vao.pack_forget()
        else:
            box_planta.pack_forget()

        if v_gerar_tab.get():
            box_tab.pack(fill="x", pady=(6, 2))
        else:
            box_tab.pack_forget()

        # Visibilidade do card de Armacao
        if v_armar.get():
            box_arm.pack(fill="x", pady=(6, 2))
            is_pliss = (v_tipo.get() == "PLISSADA")
            if v_desenhar_planta.get():
                row_chk_arm_pl.pack(fill="x", pady=2)
            else:
                row_chk_arm_pl.pack_forget()

            if v_armar_corte.get():
                if is_pliss:
                    box_arm_corte_norm.pack_forget()
                    box_arm_corte_pliss.pack(fill="x")
                else:
                    box_arm_corte_pliss.pack_forget()
                    box_arm_corte_norm.pack(fill="x")
            else:
                box_arm_corte_norm.pack_forget()
                box_arm_corte_pliss.pack_forget()

            if v_desenhar_planta.get() and v_armar_planta.get():
                box_arm_planta.pack(fill="x")
                if is_pliss:
                    row_ferros_deg.pack(fill="x", pady=2)
                else:
                    row_ferros_deg.pack_forget()
                if v_com_dobra.get():
                    row_comp_dobra.pack(fill="x", pady=2)
                else:
                    row_comp_dobra.pack_forget()
            else:
                box_arm_planta.pack_forget()
        else:
            box_arm.pack_forget()

    # Reagir automaticamente a qualquer digitacao nos campos numericos
    for _v in (
        v_espessura, v_piso, v_espelho, v_esp_prim, v_esp_ult,
        v_n1, v_n2, v_pat_part, v_pat_int, v_pat_cheg,
        v_larg_1lance, v_larg_l1, v_larg_l2, v_vao,
        v_viga_larg, v_viga_alt, v_cob,
        v_espac, v_qtd, v_cobr, v_espac_dist,
        v_espac_pl, v_cobr_pl, v_ferros_deg, v_comp_dobra,
        v_espac_pliss, v_mult_pliss, v_cobr_pliss, v_espac_dist_pliss,
    ):
        _v.trace_add("write", lambda *_args: _agendar_preview(False))

    root.bind("<Escape>", _cancelar)
    root.protocol("WM_DELETE_WINDOW", _cancelar)

    _atualizar_visibilidade()
    root.after(40, lambda: _renderizar_preview(fit=True))
    root.mainloop()
    return resultado["dados"]


def pedir_dados_janela_windows():
    """Abre a janela G3 de Desenhar Escada em processo pythonw isolado (sem conflito Tcl/Tk no EAG)."""
    py_exe = _localizar_pythonw()
    script_path = os.path.abspath(__file__)
    if py_exe and os.path.exists(script_path):
        pasta_temp = os.environ.get("TEMP", os.path.dirname(script_path))
        json_out = os.path.join(pasta_temp, "g3_escada_dados_%d.json" % os.getpid())
        if os.path.exists(json_out):
            try:
                os.remove(json_out)
            except Exception:
                pass
        try:
            creationflags = 0x08000000  # CREATE_NO_WINDOW
            subprocess.run(
                [py_exe, script_path, "--dialog-escada", json_out],
                cwd=os.path.dirname(script_path),
                creationflags=creationflags,
                check=False,
            )
            if os.path.exists(json_out):
                with open(json_out, "r", encoding="utf-8") as fp:
                    dados = json.load(fp)
                try:
                    os.remove(json_out)
                except Exception:
                    pass
                return dados
            return None
        except Exception:
            pass

    return _executar_dialogo_escada_tk()


# ==============================================================================
# FUNÇÕES AUXILIARES DE GEOMETRIA
# ==============================================================================
def obter_fundo_lance(p1x, p1y, p2x, p2y, espessura):
    """Calcula a reta paralela da face inferior da laje inclinada (matematica pura)."""
    dx = p2x - p1x
    dy = p2y - p1y
    comp = math.hypot(dx, dy)
    if comp < 1e-9:
        return p1x, p1y - espessura, p2x, p2y - espessura
    nx1, ny1 = -dy / comp, dx / comp
    nx2, ny2 = dy / comp, -dx / comp
    if ny1 < ny2:
        nx, ny = nx1, ny1
    else:
        nx, ny = nx2, ny2
    return (
        p1x + nx * espessura, p1y + ny * espessura,
        p2x + nx * espessura, p2y + ny * espessura,
    )


def calcular_x_no_y(x1, y1, x2, y2, y_alvo):
    """Calcula o X correspondente a um Y em uma reta (x1, y1) -> (x2, y2)."""
    if abs(y2 - y1) > 1e-9:
        t = (y_alvo - y1) / (y2 - y1)
        return x1 + t * (x2 - x1)
    return x1


def calcular_y_no_x(x1, y1, x2, y2, x_alvo):
    """Calcula o Y correspondente a um X em uma reta (x1, y1) -> (x2, y2)."""
    if abs(x2 - x1) > 1e-9:
        t = (x_alvo - x1) / (x2 - x1)
        return y1 + t * (y2 - y1)
    return y1


# ==============================================================================
# FUNÇÃO DE DESENHO DA GEOMETRIA NO TQS
# ==============================================================================
def desenhar_perfil_escada(dwg, x0, y0, dados):
    num_lances = dados.get("num_lances", 2)
    piso = float(dados["piso"])
    espelho = float(dados["espelho"])
    espessura = float(dados["espessura"])
    viga_largura = float(dados["viga_largura"])
    viga_altura = float(dados["viga_altura"])
    largura_escada = float(dados.get("largura_escada", 100.0))

    alterar_extremos = dados.get("alterar_extremos", False)
    if isinstance(alterar_extremos, str):
        alterar_extremos = (alterar_extremos.lower() in ["true", "1", "sim"])

    if alterar_extremos:
        espelho_primeiro = float(dados.get("espelho_primeiro", espelho))
        espelho_ultimo = float(dados.get("espelho_ultimo", espelho))
    else:
        espelho_primeiro = espelho
        espelho_ultimo = espelho

    tem_patamar_partida = dados.get("tem_patamar_partida", True)
    if isinstance(tem_patamar_partida, str):
        tem_patamar_partida = (tem_patamar_partida.lower() in ["true", "1", "sim"])

    tem_patamar_chegada = dados.get("tem_patamar_chegada", True)
    if isinstance(tem_patamar_chegada, str):
        tem_patamar_chegada = (tem_patamar_chegada.lower() in ["true", "1", "sim"])

    patamar_partida = float(dados.get("patamar_partida", 150))
    patamar_int_1 = float(dados.get("patamar_intermediario_1", 120))
    patamar_chegada = float(dados.get("patamar_chegada", 150))

    n1 = int(dados["n_degraus_1"])
    n2 = int(dados.get("n_degraus_2", 0))

    draw = dwg.draw

    # --------------------------------------------------------------------------
    # 1. LANCE 1 (NIVEL 241) - Apenas a parte de baixo (Viga Partida, Degraus e Fundo Lance 1)
    # --------------------------------------------------------------------------
    draw.level = 241
    draw.color = -1
    draw.style = -1

    if num_lances == 1:
        if n1 > 1:
            y_topo_l1 = y0 + espelho_primeiro + (n1 - 2) * espelho + espelho_ultimo
        else:
            y_topo_l1 = y0 + espelho_primeiro
    else:
        y_topo_l1 = y0 + espelho_primeiro + (n1 - 1) * espelho

    y_fundo_pat1 = y_topo_l1 - espessura

    # Degraus Lance 1
    x, y = x0, y0
    for i in range(n1):
        if num_lances > 1 and i == n1 - 1:
            if y < y_fundo_pat1:
                draw.Line(x, y, x, y_fundo_pat1)
            y = y_topo_l1
        else:
            if i == 0:
                h_esp = espelho_primeiro
            elif num_lances == 1 and i == n1 - 1:
                h_esp = espelho_ultimo
            else:
                h_esp = espelho

            draw.Line(x, y, x, y + h_esp)
            y += h_esp

        if i < n1 - 1:
            draw.Line(x, y, x + piso, y)
            x += piso

    x_inicio_l2 = x

    tipo_escada = dados.get("tipo_escada", "CONVENCIONAL")
    is_plissada = (tipo_escada == "PLISSADA")

    if is_plissada:
        # ======================================================================
        # FUNDO PLISSADO - LANCE 1
        # ======================================================================
        if tem_patamar_partida:
            x_partida = x0 - patamar_partida
            y_partida = y0
            draw.Line(x_partida, y_partida, x0, y0)

            y_base_partida = y0 - espessura
            draw.Line(x_partida, y_base_partida, x0 + espessura, y_base_partida)

            # Viga de Partida
            x_viga_s_ini = x_partida - viga_largura
            x_viga_s_meio = x_partida
            y_viga_s_topo = y0
            y_viga_s_base = y0 - viga_altura
            y_viga_s_corte = y0 - espessura

            draw.Line(x_viga_s_ini, y_viga_s_topo, x_viga_s_ini, y_viga_s_base)
            draw.Line(x_viga_s_ini, y_viga_s_base, x_viga_s_meio, y_viga_s_base)
            draw.Line(x_viga_s_meio, y_viga_s_base, x_viga_s_meio, y_viga_s_corte)
            draw.Line(x_viga_s_ini, y_viga_s_topo, x_partida, y_viga_s_topo)
        else:
            x_viga_s_ini = x0 - viga_largura
            y_viga_s_topo = y0
            y_viga_s_base = y0 - viga_altura

            draw.Line(x_viga_s_ini, y_viga_s_topo, x0, y_viga_s_topo)
            draw.Line(x_viga_s_ini, y_viga_s_topo, x_viga_s_ini, y_viga_s_base)
            draw.Line(x_viga_s_ini, y_viga_s_base, x0, y_viga_s_base)
            draw.Line(x0, y_viga_s_base, x0, y0 - espessura)
            draw.Line(x0, y0 - espessura, x0 + espessura, y0 - espessura)

        # 1º espelho vertical do fundo plissado
        draw.Line(x0 + espessura, y0 - espessura, x0 + espessura, y0 + espelho_primeiro - espessura)

        y_curr = y0 + espelho_primeiro
        for i in range(n1 - 1):
            x_start = x0 + i * piso + espessura
            x_end = x0 + (i + 1) * piso + espessura
            draw.Line(x_start, y_curr - espessura, x_end, y_curr - espessura)

            if i < n1 - 2:
                h_next_esp = espelho
            else:
                h_next_esp = espelho_ultimo if num_lances == 1 else espelho

            draw.Line(x_end, y_curr - espessura, x_end, y_curr + h_next_esp - espessura)
            y_curr += h_next_esp

        if num_lances == 1:
            x_fim_pat1 = x_inicio_l2 + (patamar_chegada if tem_patamar_chegada else 0.0)
            x_viga_p1_ext = x_fim_pat1 + viga_largura
            if tem_patamar_chegada:
                draw.Line(x_inicio_l2, y_topo_l1, x_fim_pat1, y_topo_l1)
                draw.Line(x_inicio_l2 + espessura, y_fundo_pat1, x_fim_pat1, y_fundo_pat1)
                draw.Line(x_fim_pat1, y_topo_l1, x_viga_p1_ext, y_topo_l1)
                draw.Line(x_viga_p1_ext, y_topo_l1, x_viga_p1_ext, y_topo_l1 - viga_altura)
                draw.Line(x_viga_p1_ext, y_topo_l1 - viga_altura, x_fim_pat1, y_topo_l1 - viga_altura)
                draw.Line(x_fim_pat1, y_topo_l1 - viga_altura, x_fim_pat1, y_fundo_pat1)
            else:
                draw.Line(x_inicio_l2, y_topo_l1, x_viga_p1_ext, y_topo_l1)
                draw.Line(x_viga_p1_ext, y_topo_l1, x_viga_p1_ext, y_topo_l1 - viga_altura)
                draw.Line(x_viga_p1_ext, y_topo_l1 - viga_altura, x_inicio_l2 + espessura, y_topo_l1 - viga_altura)
                draw.Line(x_inicio_l2 + espessura, y_topo_l1 - viga_altura, x_inicio_l2 + espessura, y_fundo_pat1)
            return
    else:
        # ======================================================================
        # FUNDO CONVENCIONAL (RETO) - LANCE 1
        # ======================================================================
        p1x, p1y = x0 + piso, y0 + espelho_primeiro
        p2x, p2y = x0 + (n1 - 1) * piso, y0 + espelho_primeiro + (n1 - 2) * espelho if n1 > 1 else (p1x + piso, p1y + espelho)
        f1_x1, f1_y1, f1_x2, f1_y2 = obter_fundo_lance(p1x, p1y, p2x, p2y, espessura)

        if tem_patamar_partida:
            x_partida = x0 - patamar_partida
            y_partida = y0
            draw.Line(x_partida, y_partida, x0, y0)

            y_base_partida = y0 - espessura
            x_base_partida_fim = calcular_x_no_y(f1_x1, f1_y1, f1_x2, f1_y2, y_base_partida)
            draw.Line(x_partida, y_base_partida, x_base_partida_fim, y_base_partida)

            # Viga de Partida
            x_viga_s_ini = x_partida - viga_largura
            x_viga_s_meio = x_partida
            y_viga_s_topo = y0
            y_viga_s_base = y0 - viga_altura
            y_viga_s_corte = y0 - espessura

            draw.Line(x_viga_s_ini, y_viga_s_topo, x_viga_s_ini, y_viga_s_base)
            draw.Line(x_viga_s_ini, y_viga_s_base, x_viga_s_meio, y_viga_s_base)
            draw.Line(x_viga_s_meio, y_viga_s_base, x_viga_s_meio, y_viga_s_corte)
            draw.Line(x_viga_s_ini, y_viga_s_topo, x_partida, y_viga_s_topo)

            x_fundo_l1_ini = x_base_partida_fim
            y_fundo_l1_ini = y_base_partida
        else:
            x_viga_s_ini = x0 - viga_largura
            y_viga_s_topo = y0
            y_viga_s_base = y0 - viga_altura
            y_fundo_no_x0 = calcular_y_no_x(f1_x1, f1_y1, f1_x2, f1_y2, x0)

            draw.Line(x_viga_s_ini, y_viga_s_topo, x0, y_viga_s_topo)
            draw.Line(x_viga_s_ini, y_viga_s_topo, x_viga_s_ini, y_viga_s_base)
            draw.Line(x_viga_s_ini, y_viga_s_base, x0, y_viga_s_base)
            draw.Line(x0, y_viga_s_base, x0, y_fundo_no_x0)

            x_fundo_l1_ini = x0
            y_fundo_l1_ini = y_fundo_no_x0

        # Linha inclinada de fundo do Lance 1 (NIVEL 241)
        x_fundo_l1_fim = calcular_x_no_y(f1_x1, f1_y1, f1_x2, f1_y2, y_fundo_pat1)
        draw.Line(x_fundo_l1_ini, y_fundo_l1_ini, x_fundo_l1_fim, y_fundo_pat1)

        # Caso seja 1 lance apenas
        if num_lances == 1:
            x_fim_pat1 = x_inicio_l2 + (patamar_chegada if tem_patamar_chegada else 0.0)
            x_viga_p1_ext = x_fim_pat1 + viga_largura
            if tem_patamar_chegada:
                draw.Line(x_inicio_l2, y_topo_l1, x_fim_pat1, y_topo_l1)
                draw.Line(x_fundo_l1_fim, y_fundo_pat1, x_fim_pat1, y_fundo_pat1)
                draw.Line(x_fim_pat1, y_topo_l1, x_viga_p1_ext, y_topo_l1)
                draw.Line(x_viga_p1_ext, y_topo_l1, x_viga_p1_ext, y_topo_l1 - viga_altura)
                draw.Line(x_viga_p1_ext, y_topo_l1 - viga_altura, x_fim_pat1, y_topo_l1 - viga_altura)
                draw.Line(x_fim_pat1, y_topo_l1 - viga_altura, x_fim_pat1, y_fundo_pat1)
            else:
                y_fundo_no_xtopo = calcular_y_no_x(f1_x1, f1_y1, f1_x2, f1_y2, x_inicio_l2)
                draw.Line(x_inicio_l2, y_topo_l1, x_viga_p1_ext, y_topo_l1)
                draw.Line(x_viga_p1_ext, y_topo_l1, x_viga_p1_ext, y_topo_l1 - viga_altura)
                draw.Line(x_viga_p1_ext, y_topo_l1 - viga_altura, x_inicio_l2, y_topo_l1 - viga_altura)
                draw.Line(x_inicio_l2, y_topo_l1 - viga_altura, x_inicio_l2, y_fundo_no_xtopo)
                draw.Line(x_fundo_l1_ini, y_fundo_l1_ini, x_inicio_l2, y_fundo_no_xtopo)
            return

    # --------------------------------------------------------------------------
    # 2. LANCE 2 (NIVEL 242) - Patamar Intermediario, Degraus Lance 2, Fundo e Chegada
    # --------------------------------------------------------------------------
    draw.level = 242
    draw.color = -1
    draw.style = -1

    # Patamar Intermediario 1 e Viga Direita (NIVEL 242)
    x_fim_pat1 = x_inicio_l2 + patamar_int_1
    x_viga_p1_ext = x_fim_pat1 + viga_largura

    draw.Line(x_inicio_l2, y_topo_l1, x_fim_pat1, y_topo_l1)
    draw.Line(x_fim_pat1, y_topo_l1, x_viga_p1_ext, y_topo_l1)
    draw.Line(x_viga_p1_ext, y_topo_l1, x_viga_p1_ext, y_topo_l1 - viga_altura)
    draw.Line(x_viga_p1_ext, y_topo_l1 - viga_altura, x_fim_pat1, y_topo_l1 - viga_altura)
    draw.Line(x_fim_pat1, y_topo_l1 - viga_altura, x_fim_pat1, y_fundo_pat1)

    x, y = x_inicio_l2, y_topo_l1
    if n2 > 1:
        y_topo_l2 = y_topo_l1 + (n2 - 1) * espelho + espelho_ultimo
    else:
        y_topo_l2 = y_topo_l1 + (espelho_ultimo if n2 == 1 else 0)

    # Degraus Lance 2 (topo)
    for i in range(n2):
        if i == n2 - 1:
            h_esp = espelho_ultimo
        else:
            h_esp = espelho

        draw.Line(x, y, x, y + h_esp)
        y += h_esp

        if i < n2 - 1:
            draw.Line(x, y, x - piso, y)
            x -= piso

    x_topo_l2 = x

    if is_plissada:
        # ======================================================================
        # FUNDO PLISSADO - LANCE 2
        # ======================================================================
        # Fundo do patamar intermediario conectando ao Lance 2
        draw.Line(x_inicio_l2 - espessura, y_fundo_pat1, x_fim_pat1, y_fundo_pat1)

        # 1º espelho vertical do Lance 2
        draw.Line(x_inicio_l2 - espessura, y_topo_l1 - espessura, x_inicio_l2 - espessura, y_topo_l1 + espelho - espessura)

        y_curr = y_topo_l1 + espelho
        for j in range(n2 - 1):
            x_start = x_inicio_l2 - j * piso - espessura
            x_end = x_inicio_l2 - (j + 1) * piso - espessura
            draw.Line(x_start, y_curr - espessura, x_end, y_curr - espessura)

            if j < n2 - 2:
                h_next_esp = espelho
            else:
                h_next_esp = espelho_ultimo

            draw.Line(x_end, y_curr - espessura, x_end, y_curr + h_next_esp - espessura)
            y_curr += h_next_esp

        # Chegada Lance 2
        y_fundo_chegada = y_topo_l2 - espessura
        if tem_patamar_chegada:
            x_fim_chegada = x_topo_l2 - patamar_chegada
            draw.Line(x_topo_l2, y_topo_l2, x_fim_chegada, y_topo_l2)
            draw.Line(x_topo_l2 - espessura, y_fundo_chegada, x_fim_chegada, y_fundo_chegada)

            # Viga de Chegada (Lado Esquerdo Superior)
            x_viga_c_ext = x_fim_chegada - viga_largura
            draw.Line(x_fim_chegada, y_topo_l2, x_viga_c_ext, y_topo_l2)
            draw.Line(x_viga_c_ext, y_topo_l2, x_viga_c_ext, y_topo_l2 - viga_altura)
            draw.Line(x_viga_c_ext, y_topo_l2 - viga_altura, x_fim_chegada, y_topo_l2 - viga_altura)
            draw.Line(x_fim_chegada, y_topo_l2 - viga_altura, x_fim_chegada, y_fundo_chegada)
        else:
            x_viga_c_ext = x_topo_l2 - viga_largura
            draw.Line(x_topo_l2, y_topo_l2, x_viga_c_ext, y_topo_l2)
            draw.Line(x_viga_c_ext, y_topo_l2, x_viga_c_ext, y_topo_l2 - viga_altura)
            draw.Line(x_viga_c_ext, y_topo_l2 - viga_altura, x_topo_l2 - espessura, y_topo_l2 - viga_altura)
            draw.Line(x_topo_l2 - espessura, y_topo_l2 - viga_altura, x_topo_l2 - espessura, y_fundo_chegada)
    else:
        # ======================================================================
        # FUNDO CONVENCIONAL (RETO) - LANCE 2
        # ======================================================================
        p2_1x, p2_1y = x_inicio_l2 - piso, y_topo_l1 + espelho
        p2_2x, p2_2y = x_inicio_l2 - (n2 - 1) * piso, y_topo_l1 + (n2 - 1) * espelho if n2 > 1 else (p2_1x - piso, p2_1y + espelho)
        f2_x1, f2_y1, f2_x2, f2_y2 = obter_fundo_lance(p2_1x, p2_1y, p2_2x, p2_2y, espessura)

        # O Fundo do Lance 2 desce ate a cota de baixo do patamar (y_fundo_pat1)
        x_fundo_l2_no_pat1 = calcular_x_no_y(f2_x1, f2_y1, f2_x2, f2_y2, y_fundo_pat1)

        # Linha de BAIXO do patamar 1 (Nivel 242)
        draw.Line(x_fundo_l2_no_pat1, y_fundo_pat1, x_fim_pat1, y_fundo_pat1)

        # ==========================================================================
        # CASO 2 LANCES: Finaliza o Lance 2 no patamar de chegada superior a esquerda
        # ==========================================================================
        if tem_patamar_chegada:
            x_fim_chegada = x_topo_l2 - patamar_chegada
            draw.Line(x_topo_l2, y_topo_l2, x_fim_chegada, y_topo_l2)

            y_fundo_chegada = y_topo_l2 - espessura
            x_fundo_l2_fim = calcular_x_no_y(f2_x1, f2_y1, f2_x2, f2_y2, y_fundo_chegada)

            draw.Line(x_fundo_l2_no_pat1, y_fundo_pat1, x_fundo_l2_fim, y_fundo_chegada)
            draw.Line(x_fundo_l2_fim, y_fundo_chegada, x_fim_chegada, y_fundo_chegada)

            # Viga de Chegada (Lado Esquerdo Superior)
            x_viga_c_ext = x_fim_chegada - viga_largura
            draw.Line(x_fim_chegada, y_topo_l2, x_viga_c_ext, y_topo_l2)
            draw.Line(x_viga_c_ext, y_topo_l2, x_viga_c_ext, y_topo_l2 - viga_altura)
            draw.Line(x_viga_c_ext, y_topo_l2 - viga_altura, x_fim_chegada, y_topo_l2 - viga_altura)
            draw.Line(x_fim_chegada, y_topo_l2 - viga_altura, x_fim_chegada, y_fundo_chegada)
        else:
            x_viga_c_ext = x_topo_l2 - viga_largura
            y_fundo_no_xtopo2 = calcular_y_no_x(f2_x1, f2_y1, f2_x2, f2_y2, x_topo_l2)

            draw.Line(x_topo_l2, y_topo_l2, x_viga_c_ext, y_topo_l2)
            draw.Line(x_viga_c_ext, y_topo_l2, x_viga_c_ext, y_topo_l2 - viga_altura)
            draw.Line(x_viga_c_ext, y_topo_l2 - viga_altura, x_topo_l2, y_topo_l2 - viga_altura)
            draw.Line(x_topo_l2, y_topo_l2 - viga_altura, x_topo_l2, y_fundo_no_xtopo2)
            draw.Line(x_fundo_l2_no_pat1, y_fundo_pat1, x_topo_l2, y_fundo_no_xtopo2)

    # Indicacao do Corte de 2 lances (CORTE B-B)
    x_rotulo_bb = x_viga_s_ini + 10.0
    y_rotulo_bb = (y0 - viga_altura) - 120.0
    desenhar_indicacao_corte(dwg, x_rotulo_bb, y_rotulo_bb, "CORTE B-B", "ESCALA: 1/20")


# ==============================================================================
# DESENHO DA PLANTA DA ESCADA
# ==============================================================================
def desenhar_planta_escada(dwg, x0, y0, dados):
    """Desenha a vista em planta (forma) da escada com cotas completas, vigas e anotacoes."""
    num_lances = dados.get("num_lances", 2)
    piso = float(dados["piso"])
    viga_largura = float(dados["viga_largura"])
    viga_altura = float(dados["viga_altura"])

    largura_l1 = float(dados.get("largura_lance_1", 120.0))
    largura_l2 = float(dados.get("largura_lance_2", 105.5))
    vao_lances = float(dados.get("vao_lances", 0.0))

    tem_patamar_partida = dados.get("tem_patamar_partida", True)
    if isinstance(tem_patamar_partida, str):
        tem_patamar_partida = (tem_patamar_partida.lower() in ["true", "1", "sim"])

    tem_patamar_chegada = dados.get("tem_patamar_chegada", True)
    if isinstance(tem_patamar_chegada, str):
        tem_patamar_chegada = (tem_patamar_chegada.lower() in ["true", "1", "sim"])

    patamar_partida = float(dados.get("patamar_partida", 150))
    patamar_int_1 = float(dados.get("patamar_intermediario_1", 120))
    patamar_chegada = float(dados.get("patamar_chegada", 150))

    n1 = int(dados["n_degraus_1"])
    n2 = int(dados.get("n_degraus_2", 0))

    draw = dwg.draw
    draw.level = 242
    draw.color = -1
    draw.style = -1  # Verde para forma

    dist_offset = viga_altura + 370.0
    y_planta_top = y0 - dist_offset

    if num_lances == 1:
        # ======================================================================
        # PLANTA: 1 LANCE
        # ======================================================================
        y_min_int = y_planta_top - largura_l1
        y_max_int = y_planta_top
        y_min_ext = y_min_int - viga_largura
        y_max_ext = y_max_int + viga_largura

        x_deg_ini = x0
        x_deg_fim = x0 + (n1 - 1) * piso

        pat_esq = patamar_partida if tem_patamar_partida else 0.0
        pat_dir = patamar_chegada if tem_patamar_chegada else 0.0

        x_min_int = x_deg_ini - pat_esq
        x_min_ext = x_min_int - viga_largura
        x_max_int = x_deg_fim + pat_dir
        x_max_ext = x_max_int + viga_largura

        # Retangulo Externo (Caixa de Escada / Vigas)
        draw.Line(x_min_ext, y_min_ext, x_max_ext, y_min_ext)
        draw.Line(x_max_ext, y_min_ext, x_max_ext, y_max_ext)
        draw.Line(x_max_ext, y_max_ext, x_min_ext, y_max_ext)
        draw.Line(x_min_ext, y_max_ext, x_min_ext, y_min_ext)

        # Retangulo Interno
        draw.Line(x_min_int, y_min_int, x_max_int, y_min_int)
        draw.Line(x_max_int, y_min_int, x_max_int, y_max_int)
        draw.Line(x_max_int, y_max_int, x_min_int, y_max_int)
        draw.Line(x_min_int, y_max_int, x_min_int, y_min_int)

        # Linhas divisorias de patamares
        if tem_patamar_partida:
            draw.Line(x_deg_ini, y_min_int, x_deg_ini, y_max_int)
        if tem_patamar_chegada:
            draw.Line(x_deg_fim, y_min_int, x_deg_fim, y_max_int)

        # Degraus
        for i in range(1, n1 - 1):
            x_deg = x_deg_ini + i * piso
            draw.Line(x_deg, y_min_int, x_deg, y_max_int)

        # Numeracao dos degraus
        draw.color = 7  # Branco/Texto
        for i in range(n1):
            x_c = (x_deg_ini - 0.5 * piso) if i == 0 else (x_deg_ini + (i - 0.5) * piso)
            y_c = y_min_int + largura_l1 / 2.0
            draw.Text(x_c - 4.0, y_c - 4.0, 8.0, 0.0, f"{i + 1:02d}")

        # Seta de fluxo
        draw.level = 241
        draw.color = -1  # Por nivel
        draw.style = -1  # -1 por nivel
        try:
            dwg.settings.originalColorsMode = 0
        except Exception:
            pass
        x_seta_start = x_deg_ini + piso * 0.5
        x_seta_end = x_deg_fim + (pat_dir * 0.5 if tem_patamar_chegada else 0.0)
        y_seta = y_min_int + largura_l1 / 2.0
        draw.Line(x_seta_start, y_seta, x_seta_end, y_seta)
        draw.Line(x_seta_end, y_seta, x_seta_end - 10.0, y_seta + 5.0)
        draw.Line(x_seta_end, y_seta, x_seta_end - 10.0, y_seta - 5.0)
        draw.Text(x_seta_start + 10.0, y_seta + 6.0, 8.0, 0.0, "DESCE")

        # COTAS
        y_cota_top1 = y_max_ext + 35.0
        y_cota_top2 = y_max_ext + 70.0

        # Cotas parciais
        dwg.dim.DimHorizontal(x_min_ext, y_max_ext, x_min_int, y_max_ext, x_min_ext, y_cota_top1)
        if tem_patamar_partida:
            dwg.dim.DimHorizontal(x_min_int, y_max_ext, x_deg_ini, y_max_ext, x_min_int, y_cota_top1)

        for i in range(n1 - 1):
            x_a = x_deg_ini + i * piso
            x_b = x_a + piso
            dwg.dim.DimHorizontal(x_a, y_max_ext, x_b, y_max_ext, x_a, y_cota_top1)

        if tem_patamar_chegada:
            dwg.dim.DimHorizontal(x_deg_fim, y_max_ext, x_max_int, y_max_ext, x_deg_fim, y_cota_top1)
        dwg.dim.DimHorizontal(x_max_int, y_max_ext, x_max_ext, y_max_ext, x_max_int, y_cota_top1)

        # Cota total horizontal
        dwg.dim.DimHorizontal(x_min_ext, y_max_ext, x_max_ext, y_max_ext, x_min_ext, y_cota_top2)

        # Cotas verticais (largura)
        x_cota_dir1 = x_max_ext + 35.0
        x_cota_dir2 = x_max_ext + 70.0
        dwg.dim.DimVertical(x_max_ext, y_min_ext, x_max_ext, y_min_int, x_cota_dir1, y_min_ext)
        dwg.dim.DimVertical(x_max_ext, y_min_int, x_max_ext, y_max_int, x_cota_dir1, y_min_int)
        dwg.dim.DimVertical(x_max_ext, y_max_int, x_max_ext, y_max_ext, x_cota_dir1, y_max_int)
        dwg.dim.DimVertical(x_max_ext, y_min_ext, x_max_ext, y_max_ext, x_cota_dir2, y_min_ext)

        # Indicacao de PLANTA BAIXA
        x_rotulo_planta = x_min_ext + 10.0
        y_rotulo_planta = y_min_ext - 60.0
        desenhar_indicacao_corte(dwg, x_rotulo_planta, y_rotulo_planta, "PLANTA BAIXA", "ESCALA: 1/20")

    elif num_lances == 2:
        # ======================================================================
        # PLANTA: 2 LANCES (Escada em U Simetrica com Vigas Envolventes)
        # ======================================================================
        largura_total = largura_l1 + vao_lances + largura_l2
        y_min_int = y_planta_top - largura_total
        y_max_int = y_planta_top
        y_min_ext = y_min_int - viga_largura
        y_max_ext = y_max_int + viga_largura

        y_l1_topo = y_min_int + largura_l1
        y_l2_base = y_l1_topo + vao_lances
        y_l2_topo = y_max_int

        # Degraus
        if n2 <= 0:
            n2 = n1

        num_pisos_l1 = n1 - 1
        num_pisos_l2 = n2 - 1
        num_deg_flight = max(num_pisos_l1, num_pisos_l2)

        x_deg_ini = x0
        x_deg_fim = x0 + num_deg_flight * piso

        # Limites individuais de cada lance
        x_l1_fim = x_deg_fim
        x_l1_ini = x_deg_fim - num_pisos_l1 * piso

        x_l2_ini = x_deg_fim
        x_l2_fim = x_deg_fim - num_pisos_l2 * piso

        # Patamares
        pat_l1 = patamar_partida if tem_patamar_partida else 0.0
        x_l1_pat_ext = x_l1_ini - pat_l1
        x_l1_viga_ext = x_l1_pat_ext - viga_largura

        pat_l2 = patamar_chegada if tem_patamar_chegada else 0.0
        x_l2_pat_ext = x_l2_fim - pat_l2
        x_l2_viga_ext = x_l2_pat_ext - viga_largura

        pat_dir = patamar_int_1

        x_min_int = min(x_l1_pat_ext, x_l2_pat_ext)
        x_min_ext = min(x_l1_viga_ext, x_l2_viga_ext)

        x_max_int = x_deg_fim + pat_dir
        x_max_ext = x_max_int + viga_largura

        # ----------------------------------------------------------------------
        # 1. LINHAS DE FORMA (Nivel 242, Cor por nivel, Estilo -1)
        # ----------------------------------------------------------------------
        draw.level = 242
        draw.color = -1
        draw.style = -1

        # Retangulo Externo Completo (Vigas Perimetrais da Caixa de Escada)
        draw.Line(x_min_ext, y_min_ext, x_max_ext, y_min_ext)
        draw.Line(x_max_ext, y_min_ext, x_max_ext, y_max_ext)
        draw.Line(x_max_ext, y_max_ext, x_min_ext, y_max_ext)
        draw.Line(x_min_ext, y_max_ext, x_min_ext, y_min_ext)

        # Retangulo Interno Completo (Borda Interna das Vigas)
        draw.Line(x_min_int, y_min_int, x_max_int, y_min_int)
        draw.Line(x_max_int, y_min_int, x_max_int, y_max_int)
        draw.Line(x_max_int, y_max_int, x_min_int, y_max_int)
        draw.Line(x_min_int, y_max_int, x_min_int, y_min_int)

        # Divisorias verticais do Patamar Esquerdo (com os lances)
        if tem_patamar_partida:
            draw.Line(x_l1_ini, y_min_int, x_l1_ini, y_l1_topo)
        if tem_patamar_chegada:
            draw.Line(x_l2_fim, y_l2_base, x_l2_fim, y_max_int)

        # Divisorias verticais do Patamar Direito (com os lances)
        draw.Line(x_l1_fim, y_min_int, x_l1_fim, y_l1_topo)
        draw.Line(x_l2_ini, y_l2_base, x_l2_ini, y_max_int)

        # (linha que separa os dois patamares)
        x_vao_esq = x_min_int
        draw.Line(x_vao_esq, y_l1_topo, x_deg_fim, y_l1_topo)
        if vao_lances > 0:
            draw.Line(x_vao_esq, y_l2_base, x_deg_fim, y_l2_base)
            draw.Line(x_vao_esq, y_l1_topo, x_vao_esq, y_l2_base)
            draw.Line(x_deg_fim, y_l1_topo, x_deg_fim, y_l2_base)

        # Degraus Lance 1 (Inferior)
        for i in range(1, num_pisos_l1):
            x_deg = x_l1_ini + i * piso
            draw.Line(x_deg, y_min_int, x_deg, y_l1_topo)

        # Degraus Lance 2 (Superior) - Desenhados a partir da direita (patamar intermediario) para a esquerda
        for j in range(1, num_pisos_l2):
            x_deg = x_l2_ini - j * piso
            draw.Line(x_deg, y_l2_base, x_deg, y_max_int)

        # ----------------------------------------------------------------------
        # 2. NUMERACAO DOS DEGRAUS E TEXTOS
        # ----------------------------------------------------------------------
        draw.color = 7  # Branco/Texto

        # Numeracao Lance 1 (01, 02, 03... da esquerda para a direita)
        for i in range(n1):
            x_c = (x_l1_ini - 0.5 * piso) if i == 0 else (x_l1_ini + (i - 0.5) * piso)
            y_c = y_min_int + largura_l1 / 2.0
            draw.Text(x_c - 4.0, y_c - 4.0, 8.0, 0.0, f"{i + 1:02d}")

        # Numeracao Lance 2 (da direita para a esquerda a partir do patamar intermediario)
        for j in range(n2):
            num_deg = n1 + 1 + j
            x_c = (x_l2_ini + 0.5 * piso) if j == 0 else (x_l2_ini - (j - 0.5) * piso)
            y_c = y_l2_base + largura_l2 / 2.0
            draw.Text(x_c - 4.0, y_c - 4.0, 8.0, 0.0, f"{num_deg:02d}")

        # Seta e Linha de Fluxo (Sentido de Subida: SOBE)
        draw.level = 241
        draw.color = -1  # Por nivel
        draw.style = -1  # -1 por nivel
        try:
            dwg.settings.originalColorsMode = 0
        except Exception:
            pass
        y_m1 = y_min_int + largura_l1 / 2.0
        y_m2 = y_l2_base + largura_l2 / 2.0
        x_m_start = x_l1_ini + piso * 0.5
        x_m_pat = x_deg_fim + pat_dir * 0.5
        x_m_arr = x_l2_fim - (pat_l2 * 0.5 if pat_l2 > 0 else 20.0)

        # Circulo de inicio no degrau 01
        r_circ = 2.5
        draw.Line(x_m_start - r_circ, y_m1, x_m_start + r_circ, y_m1)
        draw.Line(x_m_start, y_m1 - r_circ, x_m_start, y_m1 + r_circ)

        # Trajeto do fluxo
        draw.Line(x_m_start, y_m1, x_m_pat, y_m1)
        draw.Line(x_m_pat, y_m1, x_m_pat, y_m2)
        draw.Line(x_m_pat, y_m2, x_m_arr, y_m2)

        # Seta apontando para a esquerda na chegada do Lance 2
        draw.Line(x_m_arr, y_m2, x_m_arr + 12.0, y_m2 + 5.0)
        draw.Line(x_m_arr, y_m2, x_m_arr + 12.0, y_m2 - 5.0)

        # Texto SOBE posicionado de forma limpa no inicio
        draw.Text(x_l1_ini + 10.0, y_m1 + 12.0, 8.0, 0.0, "SOBE")

        # ----------------------------------------------------------------------
        # 3. LINHAS DE COTA (dwg.dim)
        # ----------------------------------------------------------------------
        y_cota_top1 = y_max_ext + 35.0
        y_cota_top2 = y_max_ext + 70.0

        # Linha 1 de Cotas Superiores (Parciais)
        # Viga Esquerda
        dwg.dim.DimHorizontal(x_min_ext, y_max_ext, x_min_int, y_max_ext, x_min_ext, y_cota_top1)

        # Patamar Esquerdo
        x_deg_esq_ref = min(x_l1_ini, x_l2_fim)
        if x_deg_esq_ref > x_min_int:
            dwg.dim.DimHorizontal(x_min_int, y_max_ext, x_deg_esq_ref, y_max_ext, x_min_int, y_cota_top1)

        # Degraus
        for i in range(num_deg_flight):
            x_a = x_deg_esq_ref + i * piso
            x_b = x_a + piso
            dwg.dim.DimHorizontal(x_a, y_max_ext, x_b, y_max_ext, x_a, y_cota_top1)

        # Patamar Direito (Intermediario 1)
        dwg.dim.DimHorizontal(x_deg_fim, y_max_ext, x_max_int, y_max_ext, x_deg_fim, y_cota_top1)

        # Viga Direita
        dwg.dim.DimHorizontal(x_max_int, y_max_ext, x_max_ext, y_max_ext, x_max_int, y_cota_top1)

        # Linha 2 de Cotas Superiores (Cota Total da Caixa da Escada)
        dwg.dim.DimHorizontal(x_min_ext, y_max_ext, x_max_ext, y_max_ext, x_min_ext, y_cota_top2)

        # Cotas Verticais a Direita
        x_cota_dir1 = x_max_ext + 35.0
        x_cota_dir2 = x_max_ext + 70.0

        # Viga Inferior
        dwg.dim.DimVertical(x_max_ext, y_min_ext, x_max_ext, y_min_int, x_cota_dir1, y_min_ext)

        # Lance 1
        dwg.dim.DimVertical(x_max_ext, y_min_int, x_max_ext, y_l1_topo, x_cota_dir1, y_min_int)

        # Vao entre Lances
        if vao_lances > 0:
            dwg.dim.DimVertical(x_max_ext, y_l1_topo, x_max_ext, y_l2_base, x_cota_dir1, y_l1_topo)

        # Lance 2
        dwg.dim.DimVertical(x_max_ext, y_l2_base, x_max_ext, y_max_int, x_cota_dir1, y_l2_base)

        # Viga Superior
        dwg.dim.DimVertical(x_max_ext, y_max_int, x_max_ext, y_max_ext, x_cota_dir1, y_max_int)

        # Cota Vertical Total
        dwg.dim.DimVertical(x_max_ext, y_min_ext, x_max_ext, y_max_ext, x_cota_dir2, y_min_ext)

        # Indicacao de PLANTA BAIXA
        x_rotulo_planta = x_min_ext + 10.0
        y_rotulo_planta = y_min_ext - 60.0
        desenhar_indicacao_corte(dwg, x_rotulo_planta, y_rotulo_planta, "PLANTA BAIXA", "ESCALA: 1/20")



# ==============================================================================
# DESENHO DO CORTE DO 1º LANCE ISOLADO (EMBAIXO DA PLANTA)
# ==============================================================================

# ==============================================================================
# DESENHO DO SIMBOLO/TITULO DO CORTE (CORTE A-A / ESCALA)
# ==============================================================================
def desenhar_indicacao_corte(dwg, x_pos, y_pos, titulo="CORTE A-A", escala="ESCALA: 1/20"):
    """Desenha o rotulo padrao de corte com circulo duplo (niveis 243 e 255), titulo (245), linha e texto (243)."""
    draw = dwg.draw

    raio_ext = 13.5
    raio_int = 12.0
    xc = x_pos
    yc = y_pos

    # 1. Circulo Interno (Nivel 255)
    draw.level = 255
    draw.color = -1
    draw.style = -1
    draw.Circle(xc, yc, raio_int)

    # 2. Circulo Externo (Nivel 243)
    draw.level = 243
    draw.color = -1
    draw.style = -1
    draw.Circle(xc, yc, raio_ext)

    # 3. Linha divisoria que toca no circulo (Nivel 243)
    x_ini_linha = xc + raio_ext
    x_texto = xc + raio_ext + 10.0
    largura_linha = max(len(titulo) * 11.5, 115.0)
    x_fim_linha = x_texto + largura_linha

    draw.level = 243
    draw.color = -1
    draw.style = -1
    draw.Line(x_ini_linha, yc, x_fim_linha, yc)

    # 4. Titulo "CORTE A-A" (Nivel 245)
    draw.level = 245
    draw.color = -1
    draw.style = -1
    draw.Text(x_texto, yc + 3.0, 13.0, 0.0, titulo)

    # 5. Texto da Escala "ESCALA: 1/20" (Nivel 243)
    draw.level = 243
    draw.color = -1
    draw.style = -1
    draw.Text(x_texto, yc - 12.0, 8.5, 0.0, escala)

def desenhar_perfil_lance1_isolado(dwg, x0, y0, dados):
    """Desenha o corte do primeiro lance isolado (com patamar intermediario e viga superior a direita)."""
    piso = float(dados["piso"])
    espelho = float(dados["espelho"])
    espessura = float(dados["espessura"])
    viga_largura = float(dados["viga_largura"])
    viga_altura = float(dados["viga_altura"])

    alterar_extremos = dados.get("alterar_extremos", False)
    if isinstance(alterar_extremos, str):
        alterar_extremos = (alterar_extremos.lower() in ["true", "1", "sim"])

    espelho_primeiro = float(dados.get("espelho_primeiro", espelho)) if alterar_extremos else espelho

    tem_patamar_partida = dados.get("tem_patamar_partida", True)
    if isinstance(tem_patamar_partida, str):
        tem_patamar_partida = (tem_patamar_partida.lower() in ["true", "1", "sim"])

    patamar_partida = float(dados.get("patamar_partida", 150))
    patamar_int_1 = float(dados.get("patamar_intermediario_1", 120))
    n1 = int(dados["n_degraus_1"])

    tipo_escada = dados.get("tipo_escada", "CONVENCIONAL")
    is_plissada = (tipo_escada == "PLISSADA")

    draw = dwg.draw
    draw.level = 242
    draw.color = -1
    draw.style = -1

    # Altura do topo do Lance 1
    y_topo_l1 = y0 + espelho_primeiro + (n1 - 1) * espelho
    y_fundo_pat1 = y_topo_l1 - espessura

    # Degraus Lance 1
    x, y = x0, y0
    for i in range(n1):
        h_esp = espelho_primeiro if i == 0 else espelho
        draw.Line(x, y, x, y + h_esp)
        y += h_esp
        if i < n1 - 1:
            draw.Line(x, y, x + piso, y)
            x += piso

    x_fim_deg_l1 = x

    if is_plissada:
        # ======================================================================
        # FUNDO PLISSADO - LANCE 1 ISOLADO
        # ======================================================================
        if tem_patamar_partida:
            x_partida = x0 - patamar_partida
            y_partida = y0
            draw.Line(x_partida, y_partida, x0, y0)

            y_base_partida = y0 - espessura
            draw.Line(x_partida, y_base_partida, x0 + espessura, y_base_partida)

            # Viga de Saida / Partida
            x_viga_s_ini = x_partida - viga_largura
            x_viga_s_meio = x_partida
            y_viga_s_topo = y0
            y_viga_s_base = y0 - viga_altura
            y_viga_s_corte = y0 - espessura

            draw.Line(x_viga_s_ini, y_viga_s_topo, x_viga_s_ini, y_viga_s_base)
            draw.Line(x_viga_s_ini, y_viga_s_base, x_viga_s_meio, y_viga_s_base)
            draw.Line(x_viga_s_meio, y_viga_s_base, x_viga_s_meio, y_viga_s_corte)
            draw.Line(x_viga_s_ini, y_viga_s_topo, x_partida, y_viga_s_topo)
        else:
            x_viga_s_ini = x0 - viga_largura
            y_viga_s_topo = y0
            y_viga_s_base = y0 - viga_altura

            draw.Line(x_viga_s_ini, y_viga_s_topo, x0, y_viga_s_topo)
            draw.Line(x_viga_s_ini, y_viga_s_topo, x_viga_s_ini, y_viga_s_base)
            draw.Line(x_viga_s_ini, y_viga_s_base, x0, y_viga_s_base)
            draw.Line(x0, y_viga_s_base, x0, y0 - espessura)
            draw.Line(x0, y0 - espessura, x0 + espessura, y0 - espessura)

        # 1º espelho vertical do fundo plissado
        draw.Line(x0 + espessura, y0 - espessura, x0 + espessura, y0 + espelho_primeiro - espessura)

        y_curr = y0 + espelho_primeiro
        for i in range(n1 - 1):
            x_start = x0 + i * piso + espessura
            x_end = x0 + (i + 1) * piso + espessura
            draw.Line(x_start, y_curr - espessura, x_end, y_curr - espessura)
            draw.Line(x_end, y_curr - espessura, x_end, y_curr + espelho - espessura)
            y_curr += espelho

        # Patamar Intermediario / Chegada do Lance 1 (Lado Direito Superior)
        x_fim_pat1 = x_fim_deg_l1 + patamar_int_1
        draw.Line(x_fim_deg_l1, y_topo_l1, x_fim_pat1, y_topo_l1)

        y_fundo_chegada = y_topo_l1 - espessura
        draw.Line(x_fim_deg_l1 + espessura, y_fundo_chegada, x_fim_pat1, y_fundo_chegada)

        # Viga de Apoio do Patamar Intermediario (Lado Direito Superior)
        x_viga_c_ext = x_fim_pat1 + viga_largura
        draw.Line(x_fim_pat1, y_topo_l1, x_viga_c_ext, y_topo_l1)
        draw.Line(x_viga_c_ext, y_topo_l1, x_viga_c_ext, y_topo_l1 - viga_altura)
        draw.Line(x_viga_c_ext, y_topo_l1 - viga_altura, x_fim_pat1, y_topo_l1 - viga_altura)
        draw.Line(x_fim_pat1, y_topo_l1 - viga_altura, x_fim_pat1, y_fundo_chegada)

    else:
        # ======================================================================
        # FUNDO CONVENCIONAL (RETO) - LANCE 1 ISOLADO
        # ======================================================================
        p1x, p1y = x0 + piso, y0 + espelho_primeiro
        p2x, p2y = x0 + (n1 - 1) * piso, y0 + espelho_primeiro + (n1 - 2) * espelho if n1 > 1 else (p1x + piso, p1y + espelho)
        f1_x1, f1_y1, f1_x2, f1_y2 = obter_fundo_lance(p1x, p1y, p2x, p2y, espessura)

        # Patamar de Partida (Lado Esquerdo Inferior)
        if tem_patamar_partida:
            x_partida = x0 - patamar_partida
            y_partida = y0
            draw.Line(x_partida, y_partida, x0, y0)

            y_base_partida = y0 - espessura
            x_base_partida_fim = calcular_x_no_y(f1_x1, f1_y1, f1_x2, f1_y2, y_base_partida)
            draw.Line(x_partida, y_base_partida, x_base_partida_fim, y_base_partida)

            # Viga de Saida / Partida
            x_viga_s_ini = x_partida - viga_largura
            x_viga_s_meio = x_partida
            y_viga_s_topo = y0
            y_viga_s_base = y0 - viga_altura
            y_viga_s_corte = y0 - espessura

            draw.Line(x_viga_s_ini, y_viga_s_topo, x_viga_s_ini, y_viga_s_base)
            draw.Line(x_viga_s_ini, y_viga_s_base, x_viga_s_meio, y_viga_s_base)
            draw.Line(x_viga_s_meio, y_viga_s_base, x_viga_s_meio, y_viga_s_corte)
            draw.Line(x_viga_s_ini, y_viga_s_topo, x_partida, y_viga_s_topo)

            x_fundo_l1_ini = x_base_partida_fim
            y_fundo_l1_ini = y_base_partida
        else:
            x_viga_s_ini = x0 - viga_largura
            y_viga_s_topo = y0
            y_viga_s_base = y0 - viga_altura
            y_fundo_no_x0 = calcular_y_no_x(f1_x1, f1_y1, f1_x2, f1_y2, x0)

            draw.Line(x_viga_s_ini, y_viga_s_topo, x0, y_viga_s_topo)
            draw.Line(x_viga_s_ini, y_viga_s_topo, x_viga_s_ini, y_viga_s_base)
            draw.Line(x_viga_s_ini, y_viga_s_base, x0, y_viga_s_base)
            draw.Line(x0, y_viga_s_base, x0, y_fundo_no_x0)

            x_fundo_l1_ini = x0
            y_fundo_l1_ini = y_fundo_no_x0

        # Patamar Intermediario / Chegada do Lance 1 (Lado Direito Superior)
        x_fim_pat1 = x_fim_deg_l1 + patamar_int_1
        draw.Line(x_fim_deg_l1, y_topo_l1, x_fim_pat1, y_topo_l1)

        y_fundo_chegada = y_topo_l1 - espessura
        x_fundo_l1_fim = calcular_x_no_y(f1_x1, f1_y1, f1_x2, f1_y2, y_fundo_chegada)

        draw.Line(x_fundo_l1_ini, y_fundo_l1_ini, x_fundo_l1_fim, y_fundo_chegada)
        draw.Line(x_fundo_l1_fim, y_fundo_chegada, x_fim_pat1, y_fundo_chegada)

        # Viga de Apoio do Patamar Intermediario (Lado Direito Superior)
        x_viga_c_ext = x_fim_pat1 + viga_largura
        draw.Line(x_fim_pat1, y_topo_l1, x_viga_c_ext, y_topo_l1)
        draw.Line(x_viga_c_ext, y_topo_l1, x_viga_c_ext, y_topo_l1 - viga_altura)
        draw.Line(x_viga_c_ext, y_topo_l1 - viga_altura, x_fim_pat1, y_topo_l1 - viga_altura)
        draw.Line(x_fim_pat1, y_topo_l1 - viga_altura, x_fim_pat1, y_fundo_chegada)

    # Indicacao de corte abaixo do 1º lance
    x_rotulo = x_viga_s_ini + 10.0
    y_rotulo = (y0 - viga_altura) - 175.0
    desenhar_indicacao_corte(dwg, x_rotulo, y_rotulo, "CORTE A-A", "ESCALA: 1/20")


# ==============================================================================
# CÁLCULO AUTOMÁTICO DE QUANTITATIVOS (ÁREA DE FORMAS E VOLUME DE CONCRETO)
# ==============================================================================
def calcular_quantitativos_escada(dados):
    """
    Calcula a Area de Formas (m2) e o Volume de Concreto (m3) da escada
    com base nas dimensoes geometricas reais.
    """
    if not dados:
        return 0.0, 0.0

    num_lances = int(dados.get("num_lances", 2))
    piso = float(dados.get("piso", 28.0))
    espelho = float(dados.get("espelho", 17.9))
    espessura = float(dados.get("espessura", 15.0))
    tipo_escada = str(dados.get("tipo_escada", "CONVENCIONAL")).upper()

    alterar_extremos = dados.get("alterar_extremos", False)
    if isinstance(alterar_extremos, str):
        alterar_extremos = (alterar_extremos.lower() in ["true", "1", "sim"])

    esp_prim = float(dados.get("espelho_primeiro", espelho)) if alterar_extremos else espelho
    esp_ult = float(dados.get("espelho_ultimo", espelho)) if alterar_extremos else espelho

    n1 = int(dados.get("n_degraus_1", 8))
    n2 = int(dados.get("n_degraus_2", 0)) if num_lances >= 2 else 0

    larg_l1 = float(dados.get("largura_lance_1", 120.0))
    larg_l2 = float(dados.get("largura_lance_2", 105.5)) if num_lances >= 2 else 0.0
    vao = float(dados.get("vao_lances", 0.0))

    tem_pat_part = dados.get("tem_patamar_partida", True)
    if isinstance(tem_pat_part, str):
        tem_pat_part = (tem_pat_part.lower() in ["true", "1", "sim"])
    pat_part = float(dados.get("patamar_partida", 150.0)) if tem_pat_part else 0.0

    tem_pat_cheg = dados.get("tem_patamar_chegada", True)
    if isinstance(tem_pat_cheg, str):
        tem_pat_cheg = (tem_pat_cheg.lower() in ["true", "1", "sim"])
    pat_cheg = float(dados.get("patamar_chegada", 150.0)) if tem_pat_cheg else 0.0

    pat_int = float(dados.get("patamar_intermediario_1", 120.0)) if num_lances >= 2 else 0.0

    vol_cm3 = 0.0
    area_form_cm2 = 0.0

    # 1. Patamares
    if tem_pat_part and pat_part > 0:
        vol_cm3 += pat_part * espessura * larg_l1
        area_form_cm2 += pat_part * larg_l1
        area_form_cm2 += pat_part * espessura

    if num_lances >= 2 and pat_int > 0:
        larg_pat_int = larg_l1 + larg_l2 + vao
        vol_cm3 += pat_int * espessura * larg_pat_int
        area_form_cm2 += pat_int * larg_pat_int
        area_form_cm2 += pat_int * espessura * 2.0

    if tem_pat_cheg and pat_cheg > 0:
        larg_cheg = larg_l2 if num_lances >= 2 else larg_l1
        vol_cm3 += pat_cheg * espessura * larg_cheg
        area_form_cm2 += pat_cheg * larg_cheg
        area_form_cm2 += pat_cheg * espessura

    # 2. Lances
    lances = [(n1, larg_l1, True)]
    if num_lances >= 2 and n2 > 0:
        lances.append((n2, larg_l2, False))

    for idx, (n_deg, larg_lance, is_l1) in enumerate(lances):
        if n_deg <= 0:
            continue
        espelhos_lance = []
        for i in range(n_deg):
            if is_l1 and i == 0:
                espelhos_lance.append(esp_prim)
            elif (not is_l1 or num_lances == 1) and i == n_deg - 1:
                espelhos_lance.append(esp_ult)
            else:
                espelhos_lance.append(espelho)

        h_total_lance = sum(espelhos_lance)
        l_horiz = max(n_deg - 1, 1) * piso
        l_inc = math.hypot(l_horiz, h_total_lance)

        # Forma dos espelhos (frente vertical)
        for h_deg in espelhos_lance:
            area_form_cm2 += h_deg * larg_lance

        if tipo_escada == "PLISSADA":
            for h_deg in espelhos_lance:
                a_deg = (piso * espessura) + (h_deg * espessura) - (espessura * espessura)
                vol_cm3 += a_deg * larg_lance
                area_form_cm2 += (piso + h_deg) * larg_lance
                area_form_cm2 += 2.0 * ((piso + h_deg) * espessura)
        else:  # CONVENCIONAL
            vol_cm3 += l_inc * espessura * larg_lance
            for h_deg in espelhos_lance:
                vol_cm3 += (piso * h_deg / 2.0) * larg_lance

            area_form_cm2 += l_inc * larg_lance
            area_lat_lado = l_inc * espessura
            for h_deg in espelhos_lance:
                area_lat_lado += (piso * h_deg / 2.0)
            area_form_cm2 += 2.0 * area_lat_lado

    vol_m3 = vol_cm3 / 1000000.0
    area_m2 = area_form_cm2 / 10000.0
    return area_m2, vol_m3


# ==============================================================================
# DESENHO DA TABELA DE CRITÉRIOS AMBIENTAIS E RESUMO DE QUANTITATIVO
# ==============================================================================
def desenhar_tabela_criterios_quantitativos(dwg, x_tab, y_tab, dados=None):
    """
    Desenha a Tabela de Classe de Agressividade Ambiental e o Resumo de Quantitativo
    a direita da escada, com layout e proporções bem ajustados.
    """
    draw = dwg.draw

    largura_tab = 320.0
    larg_col1 = 115.0
    x_div = x_tab + larg_col1
    x_fim = x_tab + largura_tab

    # ==========================================================================
    # 1. TABELA DE AGRESSIVIDADE AMBIENTAL (TOPO)
    # ==========================================================================
    h_header1 = 26.0
    h_row1 = 46.0
    h_row2 = 40.0

    y_top1 = y_tab
    y_hdr_bot1 = y_top1 - h_header1
    y_row1_bot = y_hdr_bot1 - h_row1
    y_row2_bot = y_row1_bot - h_row2

    # --- Cabecalho (Amarelo / Nivel 245) ---
    draw.level = 245
    draw.color = 2  # Amarelo
    draw.style = -1

    # Retangulo do cabecalho
    draw.Line(x_tab, y_top1, x_fim, y_top1)
    draw.Line(x_fim, y_top1, x_fim, y_hdr_bot1)
    draw.Line(x_fim, y_hdr_bot1, x_tab, y_hdr_bot1)
    draw.Line(x_tab, y_hdr_bot1, x_tab, y_top1)

    # Textos do cabecalho centralizados (Amarelo)
    draw.Text(x_tab + 75.0, y_top1 - 10.0, 6.0, 0.0, "CLASSE DE AGRESSIVIDADE AMBIENTAL")
    draw.Text(x_tab + 120.0, y_top1 - 19.5, 5.5, 0.0, "(NBR-6118: 2023)")

    # --- Corpo da Tabela 1 (Bordas Magenta / Nivel 243) ---
    draw.level = 243
    draw.color = 6  # Magenta

    # Contorno externo do corpo
    draw.Line(x_tab, y_hdr_bot1, x_fim, y_hdr_bot1)
    draw.Line(x_fim, y_hdr_bot1, x_fim, y_row2_bot)
    draw.Line(x_fim, y_row2_bot, x_tab, y_row2_bot)
    draw.Line(x_tab, y_row2_bot, x_tab, y_hdr_bot1)

    # Linha divisoria vertical (entre col1 e col2)
    draw.Line(x_div, y_hdr_bot1, x_div, y_row2_bot)

    # Linha divisoria horizontal (entre row1 e row2)
    draw.Line(x_tab, y_row1_bot, x_fim, y_row1_bot)

    # --- Obter Classe de Agressividade Ambiental e Cobrimento dos dados ---
    classe_agr = (dados.get("classe_agressividade", "III") if dados else "III").upper()

    if classe_agr == "I":
        txt_classe_l1 = "I - FRACA"
        txt_classe_l2 = "RURAL"
        txt_ac = "a/c <= 0, 65"
    elif classe_agr == "II":
        txt_classe_l1 = "II - MODERADA"
        txt_classe_l2 = "URBANO"
        txt_ac = "a/c <= 0, 60"
    elif classe_agr == "IV":
        txt_classe_l1 = "IV - MUITO FORTE"
        txt_classe_l2 = "RESPINGOS DE MARE"
        txt_ac = "a/c <= 0, 45"
    else:  # Classe III (Padrao)
        txt_classe_l1 = "III - FORTE"
        txt_classe_l2 = "AMBIENTE MARINHO"
        txt_ac = "a/c <= 0, 55"

    cob_val = float(dados.get("cobrimento_lajes", 2.0)) if dados else 2.0
    txt_cob = f"LAJES  {cob_val:.1f}cm"

    # --- Textos do Corpo da Tabela 1 (Amarelo) ---
    draw.color = 2  # Amarelo

    # Row 1 - Coluna 1: Classe de Agressividade (Centralizado)
    larg_txt1 = len(txt_classe_l1) * (6.0 * 0.8)
    x_c1 = x_tab + max((larg_col1 - larg_txt1) / 2.0, 5.0)
    draw.Text(x_c1, y_hdr_bot1 - 17.0, 6.0, 0.0, txt_classe_l1)

    larg_txt2 = len(txt_classe_l2) * (5.5 * 0.8)
    x_c2 = x_tab + max((larg_col1 - larg_txt2) / 2.0, 5.0)
    draw.Text(x_c2, y_hdr_bot1 - 30.0, 5.5, 0.0, txt_classe_l2)

    # Row 1 - Coluna 2: FATORES ATENUANTES
    draw.Text(x_div + 8.0, y_hdr_bot1 - 8.5, 5.5, 0.0, "FATORES ATENUANTES:")
    draw.Text(x_div + 8.0, y_hdr_bot1 - 16.5, 4.2, 0.0, "-Rigido controle de qualidade e")
    draw.Text(x_div + 12.0, y_hdr_bot1 - 23.5, 4.2, 0.0, "de tolerancia de medidas na obra.")
    draw.Text(x_div + 8.0, y_hdr_bot1 - 31.0, 4.2, 0.0, "-Ambientes revestidos com argamassa")
    draw.Text(x_div + 12.0, y_hdr_bot1 - 38.0, 4.2, 0.0, "e pintura.")

    # Row 2 - Coluna 1: COBRIMENTOS: LAJES
    draw.Text(x_tab + 12.0, y_row1_bot - 14.0, 5.5, 0.0, "COBRIMENTOS:")
    draw.Text(x_tab + 12.0, y_row1_bot - 26.0, 5.5, 0.0, txt_cob)

    # Row 2 - Coluna 2: FATOR AGUA/CIMENTO DO CONCRETO
    draw.Text(x_div + 8.0, y_row1_bot - 11.0, 5.5, 0.0, "FATOR AGUA/CIMENTO")
    draw.Text(x_div + 8.0, y_row1_bot - 19.5, 5.5, 0.0, "DO CONCRETO:")
    draw.Text(x_div + 60.0, y_row1_bot - 31.0, 5.5, 0.0, txt_ac)

    # ==========================================================================
    # 2. TABELA DE RESUMO DE QUANTITATIVO (ABAIXO)
    # ==========================================================================
    gap_tabelas = 22.0
    y_top2 = y_row2_bot - gap_tabelas
    h_header2 = 20.0
    h_row_q = 15.0

    y_hdr_bot2 = y_top2 - h_header2
    y_q_row1_bot = y_hdr_bot2 - h_row_q
    y_q_row2_bot = y_q_row1_bot - h_row_q

    x_div_q = x_tab + 215.0

    # --- Cabecalho Quantitativo (Amarelo) ---
    draw.level = 245
    draw.color = 2  # Amarelo

    # Retangulo cabecalho
    draw.Line(x_tab, y_top2, x_fim, y_top2)
    draw.Line(x_fim, y_top2, x_fim, y_hdr_bot2)
    draw.Line(x_fim, y_hdr_bot2, x_tab, y_hdr_bot2)
    draw.Line(x_tab, y_hdr_bot2, x_tab, y_top2)

    # Texto cabecalho centralizado
    draw.Text(x_tab + 95.0, y_top2 - 13.0, 6.5, 0.0, "**RESUMO DE QUANTITATIVO")

    # --- Grade Quantitativo (Magenta) ---
    draw.level = 243
    draw.color = 6  # Magenta

    # Contorno
    draw.Line(x_tab, y_hdr_bot2, x_fim, y_hdr_bot2)
    draw.Line(x_fim, y_hdr_bot2, x_fim, y_q_row2_bot)
    draw.Line(x_fim, y_q_row2_bot, x_tab, y_q_row2_bot)
    draw.Line(x_tab, y_q_row2_bot, x_tab, y_hdr_bot2)

    # Divisoria vertical
    draw.Line(x_div_q, y_hdr_bot2, x_div_q, y_q_row2_bot)

    # Divisoria horizontal entre formas e concreto
    draw.Line(x_tab, y_q_row1_bot, x_fim, y_q_row1_bot)

    # --- Calcular Quantitativos Reais ---
    area_m2, vol_m3 = calcular_quantitativos_escada(dados)
    txt_area = f"{area_m2:.2f} m2"
    txt_vol = f"{vol_m3:.2f} m3"

    # --- Textos Quantitativo (Amarelo) ---
    draw.color = 2  # Amarelo

    # Row 1: AREA DE FORMAS
    draw.Text(x_tab + 12.0, y_hdr_bot2 - 10.0, 5.5, 0.0, "*AREA DE FORMAS")
    larg_txt_a = len(txt_area) * (5.5 * 0.8)
    x_pos_a = x_div_q + max((105.0 - larg_txt_a) / 2.0, 5.0)
    draw.Text(x_pos_a, y_hdr_bot2 - 10.0, 5.5, 0.0, txt_area)

    # Row 2: VOLUME DE CONCRETO
    draw.Text(x_tab + 12.0, y_q_row1_bot - 10.0, 5.5, 0.0, "*VOLUME DE CONCRETO")
    larg_txt_v = len(txt_vol) * (5.5 * 0.8)
    x_pos_v = x_div_q + max((105.0 - larg_txt_v) / 2.0, 5.0)
    draw.Text(x_pos_v, y_q_row1_bot - 10.0, 5.5, 0.0, txt_vol)

    # --- Nota de Rodape ---
    draw.Text(x_tab + 80.0, y_q_row2_bot - 13.0, 6.0, 0.0, "**CONFERIR QUANTITATIVOS NA OBRA")


def _armar_corte_automatico(dwg, linhas, dados):
    """Aplica armacao automatica no corte (Normal ou Plissada) usando armacao_escada."""
    if not linhas:
        return
    try:
        import armacao_escada as _arm
    except Exception:
        return
    tipo = str(dados.get("tipo_escada", "CONVENCIONAL")).upper()
    if tipo == "PLISSADA":
        geo = _arm.identificar_geometria_escada_plissada(linhas)
        if geo is not None:
            _arm.desenhar_estribos_escada_plissada(dwg, geo, dados)
            _arm.desenhar_distribuicao_escada_plissada(dwg, geo, dados)
    else:
        geo = _arm.identificar_geometria_escada(linhas)
        if geo is not None:
            _arm.desenhar_ferro_principal_maior(dwg, geo, dados)
            _arm.desenhar_ferro_no_superior(dwg, geo, dados)
            _arm.desenhar_ferro_bordo_patamar(dwg, geo, dados)
            _arm.desenhar_armadura_distribuicao(dwg, geo, dados)


def _armar_planta_automatico(dwg, linhas, textos, dados):
    """Aplica armacao automatica na planta baixa usando armacao_escada."""
    if not linhas:
        return
    try:
        import armacao_escada as _arm
    except Exception:
        return
    geo_planta = _arm.identificar_geometria_planta_escada(linhas, textos)
    if geo_planta is not None:
        _arm.desenhar_todos_ferros_planta(dwg, geo_planta, dados)


def desenhar_escada_completa(dwg, x0, y0, dados, filtro="TUDO"):
    """
    Orquestra o desenho completo (Corte, Planta, 1o Lance isolado, Armacao e Tabela)
    tanto no DWG real do TQS quanto no motor de pre-visualizacao, respeitando os
    offsets individuais de posicao definidos na pre-visualizacao.
    filtro: "TUDO" | "CORTE" | "PLANTA" | "LANCE1"
    """
    is_preview = getattr(dwg, "_is_preview", False)
    offsets = dados.get("offsets") or {}
    offsets_ferros = dados.get("offsets_ferros") or {}

    def _off(nome):
        par = offsets.get(nome, (0.0, 0.0))
        try:
            return float(par[0]), float(par[1])
        except Exception:
            return 0.0, 0.0

    armar_escada = bool(dados.get("armar_escada", False))
    armar_corte = armar_escada and bool(dados.get("armar_corte", True))
    armar_planta = armar_escada and bool(dados.get("armar_planta", True))

    # 1. CORTE PRINCIPAL (CORTE B-B)
    if filtro in ("TUDO", "CORTE"):
        dx_c, dy_c = _off("CORTE")
        if is_preview:
            dwg.grupo_atual = "CORTE"
            dwg.reset_captura()
            desenhar_perfil_escada(dwg, x0 + dx_c, y0 + dy_c, dados)
            if armar_corte:
                linhas_c, _ = dwg.get_captura()
                _armar_corte_automatico(dwg, linhas_c, dados)
        else:
            tee = _TeeDwg(dwg, "CORTE", offsets_ferros) if armar_corte else dwg
            desenhar_perfil_escada(tee, x0 + dx_c, y0 + dy_c, dados)
            if armar_corte:
                _armar_corte_automatico(tee, tee.linhas, dados)

    desenhar_planta = dados.get("desenhar_planta", True)
    if isinstance(desenhar_planta, str):
        desenhar_planta = (desenhar_planta.lower() in ["true", "1", "sim"])

    # 2. PLANTA BAIXA
    if desenhar_planta and filtro in ("TUDO", "PLANTA"):
        dx_p, dy_p = _off("PLANTA")
        if is_preview:
            dwg.grupo_atual = "PLANTA"
            dwg.reset_captura()
            desenhar_planta_escada(dwg, x0 + dx_p, y0 + dy_p, dados)
            if armar_planta:
                linhas_p, textos_p = dwg.get_captura()
                _armar_planta_automatico(dwg, linhas_p, textos_p, dados)
        else:
            tee = _TeeDwg(dwg, "PLANTA", offsets_ferros) if armar_planta else dwg
            desenhar_planta_escada(tee, x0 + dx_p, y0 + dy_p, dados)
            if armar_planta:
                _armar_planta_automatico(tee, tee.linhas, tee.textos, dados)

    # 3. CORTE 1o LANCE ISOLADO (CORTE A-A)
    if desenhar_planta and dados.get("num_lances", 2) == 2 and filtro in ("TUDO", "LANCE1"):
        largura_l1 = float(dados.get("largura_lance_1", 120.0))
        largura_l2 = float(dados.get("largura_lance_2", 105.5))
        vao_lances = float(dados.get("vao_lances", 0.0))
        largura_total = largura_l1 + vao_lances + largura_l2
        viga_largura = float(dados.get("viga_largura", 20.0))
        viga_altura = float(dados.get("viga_altura", 40.0))

        dist_offset = viga_altura + 270.0
        y_planta_top = y0 - dist_offset
        y_planta_bot = y_planta_top - largura_total
        y_min_ext = y_planta_bot - viga_largura

        n1 = int(dados["n_degraus_1"])
        espelho = float(dados["espelho"])
        alterar_extremos = dados.get("alterar_extremos", False)
        if isinstance(alterar_extremos, str):
            alterar_extremos = (alterar_extremos.lower() in ["true", "1", "sim"])
        espelho_primeiro = float(dados.get("espelho_primeiro", espelho)) if alterar_extremos else espelho
        altura_l1 = espelho_primeiro + (n1 - 1) * espelho

        dist_offset_l1 = viga_altura + 240.0
        y0_lance1 = y_min_ext - dist_offset_l1 - altura_l1

        dx_l1, dy_l1 = _off("LANCE1")
        if is_preview:
            dwg.grupo_atual = "LANCE1"
            dwg.reset_captura()
            desenhar_perfil_lance1_isolado(dwg, x0 + dx_l1, y0_lance1 + dy_l1, dados)
            if armar_corte:
                linhas_l1, _ = dwg.get_captura()
                _armar_corte_automatico(dwg, linhas_l1, dados)
        else:
            tee = _TeeDwg(dwg, "LANCE1", offsets_ferros) if armar_corte else dwg
            desenhar_perfil_lance1_isolado(tee, x0 + dx_l1, y0_lance1 + dy_l1, dados)
            if armar_corte:
                _armar_corte_automatico(tee, tee.linhas, dados)

    # 4. TABELA DE CRITERIOS E QUANTITATIVO
    gerar_tabela = dados.get("gerar_tabela", True)
    if isinstance(gerar_tabela, str):
        gerar_tabela = (gerar_tabela.lower() in ["true", "1", "sim"])

    if gerar_tabela and filtro == "TUDO":
        num_lances = dados.get("num_lances", 2)
        piso = float(dados["piso"])
        n1 = int(dados["n_degraus_1"])
        espelho = float(dados["espelho"])
        alterar_extremos = dados.get("alterar_extremos", False)
        if isinstance(alterar_extremos, str):
            alterar_extremos = (alterar_extremos.lower() in ["true", "1", "sim"])
        espelho_primeiro = float(dados.get("espelho_primeiro", espelho)) if alterar_extremos else espelho
        altura_l1 = espelho_primeiro + (n1 - 1) * espelho

        patamar_int_1 = float(dados.get("patamar_intermediario_1", 120.0))
        patamar_chegada = float(dados.get("patamar_chegada", 150.0))
        tem_patamar_chegada = dados.get("tem_patamar_chegada", True)
        if isinstance(tem_patamar_chegada, str):
            tem_patamar_chegada = (tem_patamar_chegada.lower() in ["true", "1", "sim"])
        viga_largura = float(dados.get("viga_largura", 20.0))

        if num_lances >= 2:
            x_max_escada = x0 + (n1 - 1) * piso + patamar_int_1 + viga_largura
        else:
            x_max_escada = x0 + (n1 - 1) * piso + (patamar_chegada + viga_largura if tem_patamar_chegada else viga_largura)

        dx_t, dy_t = _off("TABELA")
        x_tabela = x_max_escada + 120.0 + dx_t
        y_tabela = y0 + altura_l1 + 10.0 + dy_t

        if is_preview:
            dwg.grupo_atual = "TABELA"
        desenhar_tabela_criterios_quantitativos(dwg, x_tabela, y_tabela, dados)


def meucmd(eag, tqsjan):
    """Funcao principal acionada pelo menu TQS."""
    dados = pedir_dados_janela_windows()

    if dados is None:
        return

    icod, x0, y0 = eag.locate.GetPoint(tqsjan, "Clique no ponto inicial da escada")
    if icod == -1:
        return

    desenhar_escada_completa(tqsjan.dwg, x0, y0, dados, filtro="TUDO")

    tqsjan.ZoomTotal()
    tqsjan.Regen()


try:
    import g3_undo as _g3_undo
    meucmd = _g3_undo.wrap_comando("Desenhar Escada", meucmd)
except Exception:
    pass


if __name__ == "__main__":
    if len(sys.argv) >= 3 and sys.argv[1] == "--dialog-escada":
        _out_path = sys.argv[2]
        _res = _executar_dialogo_escada_tk()
        if _res is not None:
            with open(_out_path, "w", encoding="utf-8") as _fp:
                json.dump(_res, _fp)
