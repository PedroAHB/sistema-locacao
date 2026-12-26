"""Três defeitos de aparência achados no teste de todas as telas no navegador (26/12/2026).

- Novo contrato e relatório: o Nº de controle é refeito quando se troca o equipamento (app/static/js/patrimonio.js); o aviso "Escolha uma opção da lista." do campo antigo ficava na tela,
  embaixo de um campo que já era opcional. Agora o aviso sai junto com o campo.
- Tela do relatório do contrato: a última linha ("Valor deste relatório") contava uma coluna a mais que o cabeçalho e a tabela ficava torta. O valor agora fica embaixo da coluna Valor.
- A janela de pergunta nunca passa da largura de onde está (a amostra do Guia de peças estourava a tela do celular).

Rodar com:
    python -m unittest tests.test_tres_ajustes_de_aparencia
"""
import re
import unittest
from pathlib import Path

from tests.ajuda_navegador import precisa_de_node, rodar_na_tela
from tests.ajuda_servidor import BaseComServidor

RAIZ = Path(__file__).resolve().parent.parent


@precisa_de_node
class TestOAvisoSaiComOCampoTrocado(BaseComServidor):
    def _rodar(self, depois):
        com_unidade, outro = self._equipamento("Máquina com unidade"), self._equipamento("Peça sem unidade")
        self._sql("INSERT INTO equipamento_unidades (equipamento_id, patrimonio) VALUES (?, ?)", com_unidade, f"U-{com_unidade}")
        return rodar_na_tela(self._pedido("GET", "/calculadora").corpo, """
          const equipamento = document.querySelector('.calc-line .l-equip'), controle = () => document.querySelector('.calc-line .l-controle');
          const escolher = (id) => { equipamento.value = String(id); ['input', 'change'].forEach(t => equipamento.dispatchEvent(new window.Event(t, {bubbles: true}))); };
          const avisos = () => document.querySelectorAll('.campo-erro').length;
          escolher(%d); await nav.avancar(50);
          const campo = controle(), casa = campo.matches.bind(campo);
          campo.matches = (s) => s === ':user-invalid' ? !campo.validity.valid : casa(s);          // o navegador de mentira não conhece :user-invalid
          campo.focus(); campo.blur(); await nav.avancar(50);
          const antes = {avisos: avisos(), obrigatorio: controle().required};
          %s
          await nav.avancar(50);
          return {antes, depois: {avisos: avisos(), obrigatorio: !!controle().required, descrito: controle().getAttribute('aria-describedby') || ''}};
        """ % (com_unidade, depois.replace("OUTRO", str(outro))))

    def test_trocar_para_um_equipamento_sem_unidade_tira_o_aviso(self):
        r = self._rodar("escolher(OUTRO);")
        self.assertEqual(r["antes"], {"avisos": 1, "obrigatorio": True})
        self.assertEqual(r["depois"], {"avisos": 0, "obrigatorio": False, "descrito": ""})

    def test_sem_trocar_o_aviso_continua(self):
        r = self._rodar("")
        self.assertEqual((r["antes"]["avisos"], r["depois"]["avisos"]), (1, 1))


class TestUltimaLinhaDoRelatorioAlinhada(BaseComServidor):
    def _linhas(self, tipo, quando, mov, equipamento):
        _, loc = self._gerar(self._cliente(), [(equipamento, 5, "mes")])
        item = self._itens(loc)[0]
        r = self._relatorio(loc, tipo, f"AL-{tipo}-{loc}", quando, mov=mov(item))
        self.assertEqual(r.tipo, "success", r.msg)
        rel = self._um("SELECT id FROM relatorios_devolucao WHERE locacao_id=?", loc)
        self._sql("UPDATE relatorios_devolucao SET valor_manual=50 WHERE id=?", rel)          # com valor, a última linha aparece em qualquer tipo
        corpo = self._pedido("GET", f"/locacoes/{loc}/relatorio/{rel}").corpo
        tabela = re.search(r"Equipamentos movimentados</h2>.*?<table>(.*?)</table>", corpo, re.S).group(1)
        cabecalho = [re.sub(r"<[^>]+>", "", t) for t in re.findall(r"<th[^>]*>(.*?)</th>", tabela.split("</thead>")[0], re.S)]
        return cabecalho, re.search(r"<tfoot>(.*?)</tfoot>", tabela, re.S).group(1)

    def test_a_ultima_linha_tem_as_colunas_do_cabecalho_e_o_valor_fica_embaixo_de_valor(self):
        eq = self._equipamento()
        tipos = (("devolucao_parcial", lambda i: [(i, 2, "")]), ("devolucao_total", lambda i: [(i, 5, "")]), ("troca_parcial", lambda i: [(i, 1, "", eq)]),
                 ("troca_total", lambda i: [(i, 5, "", eq)]), ("assistencia_tecnica", lambda i: [(i, 1, "")]),)          # na remessa esta linha não aparece
        for tipo, mov in tipos:
            with self.subTest(tipo=tipo):
                cabecalho, rodape = self._linhas(tipo, "2026-09-10T08:00", mov, eq)
                celulas = re.findall(r"<td([^>]*)>(.*?)</td>", rodape, re.S)
                larguras = [int((re.search(r'colspan="(\d+)"', a) or [0, 1])[1]) for a, _ in celulas]
                self.assertEqual(sum(larguras), len(cabecalho), cabecalho)
                coluna_do_valor = next(sum(larguras[:n]) for n, (_, texto) in enumerate(celulas) if "R$" in texto)
                self.assertEqual(cabecalho[coluna_do_valor], "Valor")


class TestJanelaNoCelular(unittest.TestCase):
    def test_a_janela_nao_passa_da_largura_de_onde_esta(self):
        css = (RAIZ / "app" / "static" / "css" / "style.css").read_text(encoding="utf-8")
        self.assertIn("max-width:100%", re.search(r"^\.janela\{(.*?)\}", css, re.S | re.M).group(1))


if __name__ == "__main__":
    unittest.main()
