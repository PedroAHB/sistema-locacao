"""Testes: a tela Atividade diz quem criou e quem alterou cada cadastro.

- cliente e fornecedor: quem, qual cadastro e QUAIS campos mudaram, sem o valor antigo nem o novo (são dados pessoais, e a Atividade fica para sempre);
- equipamento e unidade: também de quanto para quanto (preço, quantidade, situação);
- salvar sem mudar nada não escreve.

Rodar com:
    python -m unittest tests.test_quem_mexeu_nos_cadastros
"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tests.test_quem_fez_o_que_na_atividade import _Base  # noqa: E402

CLIENTE = {"tipo_pessoa": "PF", "cpf_cnpj": "529.982.247-25", "endereco": "Rua A, 1", "cidade": "", "uf": "", "cep": "", "observacoes": "", "inscricao_identidade": "", "apelido": ""}
FORNECEDOR = {"nome_fantasia": "", "cnpj_cpf": "", "telefone": "", "email": "", "endereco": "", "categoria": "", "observacoes": ""}
EQUIPAMENTO = {"categoria": "Testes", "tipo_negocio": "locacao", "tipo_precificacao": "pacote_periodo", "unidade": "unidade", "preco_diaria": "10", "preco_semana": "50", "preco_quinzena": "90",
               "preco_mes": "150", "quantidade_total": "5", "valor_aquisicao": "", "observacoes": "", "status": "disponivel"}


class TestQuemMexeuNosCadastros(_Base):
    def test_cliente(self):
        nome = f"Fulano {self._n()}"
        texto = self._uma("/clientes/novo", {**CLIENTE, "nome": nome, "telefone": "(38) 99999-0000"})
        cid = self._um("SELECT id FROM clientes WHERE nome=?", nome)
        self.assertEqual(texto, f"Cliente cadastrado por admin: {nome} (id {cid}).")
        editar, dados = f"/clientes/{cid}/editar", {**CLIENTE, "nome": nome}
        self._nenhuma(editar, dados)
        texto = self._uma(editar, {**dados, "endereco": "Rua Nova, 22", "observacoes": "ligar antes"})
        self.assertEqual(texto, f"Cliente alterado por admin: {nome} (id {cid}); mudou: endereço, observações.")         # sem o endereço
        novo_nome = f"Beltrano {self._n()}"
        self.assertEqual(self._uma(editar, {**dados, "endereco": "Rua Nova, 22", "observacoes": "ligar antes", "nome": novo_nome}),
                         f"Cliente alterado por admin: {novo_nome} (id {cid}); mudou: nome.")
        self.assertEqual(self._uma(f"/clientes/{cid}/inativar", {}), f"Cliente inativado por admin: {novo_nome} (id {cid}).")
        self.assertEqual(self._uma(f"/clientes/{cid}/inativar", {}), f"Cliente reativado por admin: {novo_nome} (id {cid}).")
        self._nenhuma(editar, {**dados, "nome": ""}, "danger")

    def test_telefone_do_cliente(self):
        cid = self._cliente()
        nome = self._um("SELECT nome FROM clientes WHERE id=?", cid)
        self.assertEqual(self._uma(f"/clientes/{cid}/telefone", {"telefone": "(38) 98888-1111", "pessoa": ""}), f"Telefone incluído por admin: final 1111, do cliente {nome} (id {cid}).")
        tel = self._um("SELECT id FROM cliente_telefones WHERE cliente_id=? ORDER BY id DESC", cid)
        dados = {"telefone": "(38) 98888-2222 (Maria)", "pessoa": ""}
        self.assertEqual(self._uma(f"/clientes/{cid}/telefone/{tel}/editar", dados), f"Telefone alterado por admin: final 2222, do cliente {nome} (id {cid}).")
        self._nenhuma(f"/clientes/{cid}/telefone/{tel}/editar", dados)

    def test_fornecedor(self):
        nome = f"Fornecedor {self._n()}"
        texto = self._uma("/fornecedores/novo", {**FORNECEDOR, "razao_social": nome})
        fid = self._um("SELECT id FROM fornecedores WHERE razao_social=?", nome)
        self.assertEqual(texto, f"Fornecedor cadastrado por admin: {nome} (id {fid}).")
        self._nenhuma(f"/fornecedores/{fid}/editar", {**FORNECEDOR, "razao_social": nome})
        self.assertEqual(self._uma(f"/fornecedores/{fid}/editar", {**FORNECEDOR, "razao_social": nome, "email": "a@b.com.br"}),
                         f"Fornecedor alterado por admin: {nome} (id {fid}); mudou: e-mail.")
        self.assertEqual(self._uma(f"/fornecedores/{fid}/inativar", {}), f"Fornecedor inativado por admin: {nome} (id {fid}).")

    def test_equipamento_e_unidade(self):
        nome = f"Máquina {self._n()}"
        texto = self._uma("/equipamentos/novo", {**EQUIPAMENTO, "nome": nome})
        eid = self._um("SELECT id FROM equipamentos WHERE nome=?", nome)
        self.assertEqual(texto, f"Equipamento cadastrado por admin: {nome} (id {eid}).")
        editar = f"/equipamentos/{eid}/editar"
        self._nenhuma(editar, {**EQUIPAMENTO, "nome": nome})
        self.assertEqual(self._uma(editar, {**EQUIPAMENTO, "nome": nome, "preco_diaria": "12", "quantidade_total": "7", "status": "indisponivel"}),
                         f"Equipamento alterado por admin: {nome} (id {eid}); mudou: situação Disponível → Indisponível, diária R$ 10,00 → R$ 12,00, quantidade total 5 → 7.")
        patrimonio = f"PAT-{self._n()}"
        self.assertEqual(self._uma(f"/equipamentos/{eid}/unidades/novo", {"patrimonio": patrimonio}), f"Unidade cadastrada por admin: patrimônio {patrimonio}, do equipamento {nome}.")
        uid = self._um("SELECT id FROM equipamento_unidades WHERE patrimonio=?", patrimonio)
        caminho = f"/equipamentos/{eid}/unidades/{uid}"
        self._nenhuma(f"{caminho}/editar", {"patrimonio": patrimonio, "observacoes": ""})
        self.assertEqual(self._uma(f"{caminho}/editar", {"patrimonio": f"{patrimonio}-B", "observacoes": "", "horimetro_ativo": "1"}),
                         f"Unidade alterada por admin: patrimônio {patrimonio}-B, do equipamento {nome}; mudou: patrimônio {patrimonio} → {patrimonio}-B, horímetro não → sim.")
        self.assertEqual(self._uma(f"{caminho}/inativar", {}), f"Unidade inativada por admin: patrimônio {patrimonio}-B, do equipamento {nome}.")

    def test_dados_da_empresa(self):
        dados = {"empresa_nome": f"Empresa {self._n()}", "empresa_endereco": "", "empresa_telefone": "", "empresa_cnpj": ""}
        self._uma("/config/empresa", dados)
        self._nenhuma("/config/empresa", dados)
        self.assertEqual(self._uma("/config/empresa", {**dados, "empresa_telefone": "3531-0000"}), "Dados da empresa alterados por admin; mudou: telefone.")


if __name__ == "__main__":
    unittest.main()
