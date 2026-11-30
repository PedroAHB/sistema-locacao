// Resumo de Locação, primeira tela: as sugestões de cliente aparecem logo abaixo do campo enquanto a pessoa digita (sem precisar clicar em "Buscar cliente"), como na tela do contrato.
// - a lista vem de /relatorios/resumo-de-locacao/clientes.json (a mesma regra da busca da tela: sem acento, por apelido ou CPF/CNPJ, com os inativos marcados);
// - seta para baixo e para cima percorrem, Enter abre o cliente destacado, Esc fecha; sem nenhum destacado, o Enter faz a busca completa de sempre (o botão continua valendo);
// - escolher um cliente abre os contratos dele. Resposta que chega atrasada (a pessoa já digitou mais) é descartada.
(function(){
  var campo = document.getElementById('campo-busca');
  var lista = document.getElementById('sugestoes-de-cliente');
  if(!campo || !lista) return;
  var enderecoDaLista = campo.getAttribute('data-sugestoes');
  var enderecoDoCliente = '/relatorios/resumo-de-locacao?cliente=';
  var espera = null, pedido = 0, ativo = -1;

  function opcoes(){ return Array.prototype.slice.call(lista.querySelectorAll('.rl-sugestao')); }

  function fechar(){
    lista.hidden = true;
    lista.textContent = '';
    campo.setAttribute('aria-expanded', 'false');
    campo.removeAttribute('aria-activedescendant');
    ativo = -1;
  }

  function destacar(indice){
    var todas = opcoes();
    if(!todas.length) return;
    ativo = (indice + todas.length) % todas.length;
    todas.forEach(function(o, i){ o.setAttribute('aria-selected', i === ativo ? 'true' : 'false'); });
    campo.setAttribute('aria-activedescendant', todas[ativo].id);
    todas[ativo].scrollIntoView({block: 'nearest'});
  }

  function abrir(opcao){ window.location.href = enderecoDoCliente + encodeURIComponent(opcao.getAttribute('data-id')); }

  function pedacos(pai, texto, classe){
    var no = document.createElement('span');
    if(classe) no.className = classe;
    no.textContent = texto;
    pai.appendChild(no);
    return no;
  }

  function linha(c, n){
    var opcao = document.createElement('div');
    opcao.className = 'rl-sugestao';
    opcao.id = 'sugestao-' + n;
    opcao.setAttribute('role', 'option');
    opcao.setAttribute('aria-selected', 'false');
    opcao.setAttribute('data-id', c.id);
    var texto = document.createElement('span');
    texto.className = 'rl-sugestao-texto';
    pedacos(texto, c.nome, 'rl-sugestao-nome');
    if(c.apelido) pedacos(texto, ' (' + c.apelido + ')', 'faint');
    var detalhe = [c.cpf_cnpj, c.cidade].filter(Boolean).join(' · ');
    if(detalhe) pedacos(texto, detalhe, 'faint rl-sugestao-detalhe');
    opcao.appendChild(texto);
    var lado = document.createElement('span');
    lado.className = 'rl-sugestao-lado';
    if(!c.ativo) pedacos(lado, 'inativo', 'pill pill-muted');
    pedacos(lado, c.contratos + (c.contratos === 1 ? ' contrato' : ' contratos'), 'faint');
    opcao.appendChild(lado);
    return opcao;
  }

  function nota(texto){
    var aviso = document.createElement('div');
    aviso.className = 'rl-sugestao-nota faint';
    aviso.textContent = texto;
    return aviso;
  }

  function mostrar(dados, termo){
    lista.textContent = '';
    ativo = -1;
    if(!dados.clientes.length){
      lista.appendChild(nota('Nenhum cliente encontrado para “' + termo + '”.'));
    } else {
      dados.clientes.forEach(function(c, n){ lista.appendChild(linha(c, n)); });
      if(dados.achados > dados.clientes.length) lista.appendChild(nota('Mostrando os ' + dados.clientes.length + ' primeiros de ' + dados.achados + '. Digite mais letras para achar o cliente.'));
    }
    lista.hidden = false;
    campo.setAttribute('aria-expanded', 'true');
  }

  function buscar(){
    var termo = campo.value.trim();
    if(termo.length < 2){ fechar(); return; }
    var meu = ++pedido;
    fetch(enderecoDaLista + '?busca=' + encodeURIComponent(termo), {credentials: 'same-origin'})
      .then(function(r){ return r.ok ? r.json() : Promise.reject(new Error('falhou')); })
      .then(function(dados){ if(meu === pedido) mostrar(dados, termo); })
      .catch(function(){ if(meu === pedido) fechar(); });
  }

  campo.addEventListener('input', function(){
    clearTimeout(espera);
    espera = setTimeout(buscar, 200);
  });
  campo.addEventListener('keydown', function(e){
    if(e.key === 'ArrowDown' || e.key === 'ArrowUp'){
      if(lista.hidden){ buscar(); return; }
      e.preventDefault();
      destacar(ativo + (e.key === 'ArrowDown' ? 1 : -1));
    } else if(e.key === 'Enter' && !lista.hidden && ativo >= 0){
      e.preventDefault();
      abrir(opcoes()[ativo]);
    } else if(e.key === 'Escape' && !lista.hidden){
      e.preventDefault();
      fechar();
    }
  });
  campo.addEventListener('blur', function(){ setTimeout(fechar, 150); });
  lista.addEventListener('mousedown', function(e){ e.preventDefault(); });              // clicar numa sugestão não tira o foco do campo antes do clique valer
  lista.addEventListener('click', function(e){
    var opcao = e.target.closest ? e.target.closest('.rl-sugestao') : null;
    if(opcao) abrir(opcao);
  });
})();
