// Financeiro: formulário de nova conta a receber (busca de cliente e contrato com valor livre).
// (Antes ficava dentro de app/templates/financeiro.html; foi para um arquivo próprio na Fase 6.)
(function(){
  const form = document.getElementById('form-receber-novo');
  // o navegador não valida campo oculto (o obrigatório é o cliente_id): enquanto não houver cliente
  // escolhido, marca o campo VISÍVEL como inválido — o navegador barra o envio e a mensagem aparece
  // abaixo do campo, sem recarregar nada (nada do que foi digitado se perde)
  function sincronizarCliente(){
    document.getElementById('receber-cliente-busca').setCustomValidity(
      document.getElementById('receber-cliente-id').value ? '' : 'Digite o nome e escolha o cliente na lista.');
  }
  // escolher um contrato preenche o cliente dele e sugere o que ainda não tem conta como valor
  const DADOS = JSON.parse(document.getElementById("dados-da-pagina").textContent);
  const CONTRATOS = DADOS.contratos;
  const selContrato = document.getElementById('receber-contrato');
  function aoEscolherContrato(){
    const c = CONTRATOS.find(x => String(x.id) === selContrato.value);
    const busca = document.getElementById('receber-cliente-busca'), idCli = document.getElementById('receber-cliente-id');
    const valor = document.getElementById('receber-valor');
    busca.readOnly = !!c;
    if(c){
      busca.value = c.cliente_nome; idCli.value = c.cliente_id || '';
      valor.max = c.livre; if(!valor.value) valor.value = c.livre.toFixed(2);
    } else { valor.removeAttribute('max'); }
    sincronizarCliente();
  }
  selContrato.addEventListener('change', aoEscolherContrato);
  aoEscolherContrato();
  const buscaInput = document.getElementById('receber-cliente-busca');
  const clienteIdInput = document.getElementById('receber-cliente-id');
  const resultadosDiv = document.getElementById('receber-cliente-resultados');
  let buscaTimeout;

  buscaInput.addEventListener('input', () => {
    clienteIdInput.value = '';
    sincronizarCliente();
    clearTimeout(buscaTimeout);
    const termo = buscaInput.value.trim();
    if(termo.length < 2){ resultadosDiv.innerHTML = ''; return; }
    buscaTimeout = setTimeout(async () => {
      const resp = await fetch('/clientes/buscar.json?q=' + encodeURIComponent(termo));
      const dados = await resp.json();
      resultadosDiv.innerHTML = '';
      if(!dados.length) return;
      const box = document.createElement('div');
      box.style.cssText = 'position:absolute; top:2px; left:0; right:0; background:var(--surface); border:1px solid var(--border); border-radius:var(--r-md); box-shadow:var(--shadow-pop); z-index:10; max-height:220px; overflow-y:auto;';
      dados.forEach(c => {
        const item = document.createElement('div');
        item.style.cssText = 'padding:8px 12px; cursor:pointer; font-size:var(--fs-sm); border-bottom:1px solid var(--border);';
        item.textContent = c.nome + (c.cpf_cnpj ? ' — ' + c.cpf_cnpj : '');
        item.addEventListener('click', () => {
          buscaInput.value = c.nome;
          clienteIdInput.value = c.id;
          resultadosDiv.innerHTML = '';
          sincronizarCliente();
          // "change" (não "input": o "input" acima apagaria o cliente escolhido) — é o que faz a
          // mensagem de erro do campo sumir
          buscaInput.dispatchEvent(new Event('change', {bubbles: true}));
        });
        box.appendChild(item);
      });
      resultadosDiv.appendChild(box);
    }, 250);
  });

  form.addEventListener('submit', (ev) => {
    if(!clienteIdInput.value){
      ev.preventDefault();
      avisar('Escolha um cliente na lista de sugestões antes de lançar.').then(() => buscaInput.focus());
    }
  });

  // se o servidor recusar o envio, base.html devolve o que estava preenchido ("Manter o que foi
  // digitado"): aqui só é preciso refazer a marcação do cliente escolhido
  form.addEventListener('locacao:restaurado', sincronizarCliente);
})();
