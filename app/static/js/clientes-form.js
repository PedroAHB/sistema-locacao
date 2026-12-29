// Cadastro de cliente: máscara do CEP e aviso do CPF/CNPJ repetido.
// (Antes ficava dentro de app/templates/clientes_form.html; foi para um arquivo próprio na Fase 6.)
// CEP: só números, com o hífen entrando sozinho depois do 5º (o servidor também confere e padroniza)
(function(){
  var cep = document.getElementById('cep');
  if(!cep) return;
  cep.addEventListener('input', function(){
    var d = cep.value.replace(/\D/g, '').slice(0, 8);
    cep.value = d.length > 5 ? d.slice(0, 5) + '-' + d.slice(5) : d;
  });
})();

// CPF/CNPJ repetido: avisa ANTES de salvar (MEL-10 da revisão geral de 10/11/2026). Quem digita o documento vê, embaixo do campo, quem já o tem (com o link do cadastro), e ao salvar
// a página pergunta "Cadastrar mesmo assim?": homônimos legítimos existem, então só a pessoa decide. Na edição, só pergunta quando o documento foi MUDADO (um cadastro antigo que já
// tem documento repetido não pergunta a cada correção de outro campo). O servidor continua avisando depois de salvar, para quem está sem JavaScript.
(function(){
  var campo = document.getElementById('campo-cpf-cnpj');
  var aviso = document.getElementById('aviso-documento-repetido');
  if(!campo || !aviso || !window.fetch) return;
  var form = campo.form;
  var excluirId = campo.dataset.excluirId || '';        // na edição, o número do próprio cadastro (ele não conta contra si mesmo)
  var ultimo = null;                                    // a última consulta respondida: {valor, achado}
  var emAndamento = null;                               // a consulta que ainda não voltou: {valor, promessa}
  var espera = null;                                    // o temporizador que consulta depois que a pessoa para de digitar
  var liberado = false;                                 // já respondeu "sim" à pergunta: o envio seguinte passa direto

  function valorDigitado(){ return campo.value.trim(); }
  function mudou(){ return valorDigitado() !== campo.defaultValue.trim(); }

  function esconder(){
    aviso.hidden = true;
    aviso.textContent = '';
  }

  function quemJaTem(achado){
    return (achado.restrito ? 'Já existe um cliente com restrição (não alugar novamente) com este CPF/CNPJ: ' : 'Já existe um cliente ativo com este CPF/CNPJ: ') + achado.nome + '.';
  }

  function mostrar(achado){
    aviso.textContent = '';
    var caixa = document.createElement('div');
    caixa.style.minWidth = '0';
    caixa.style.flex = '1';
    var titulo = document.createElement('strong');
    titulo.textContent = quemJaTem(achado);         // o nome vem do banco: entra como texto, nunca como HTML
    var elo = document.createElement('a');
    elo.href = '/clientes/' + achado.id;
    elo.target = '_blank';                                // outra aba: o que já foi digitado aqui não se perde
    elo.rel = 'noopener';
    elo.textContent = 'Abrir esse cadastro';
    elo.style.color = 'inherit';
    elo.style.fontWeight = '600';
    elo.style.textDecoration = 'underline';
    caixa.appendChild(titulo);
    caixa.appendChild(document.createTextNode(' Se for a mesma pessoa, use o cadastro que já existe em vez de criar outro. '));
    caixa.appendChild(elo);
    aviso.appendChild(caixa);
    aviso.hidden = false;
  }

  function consultar(){
    var valor = valorDigitado();
    if(ultimo && ultimo.valor === valor) return Promise.resolve(ultimo.achado);
    if(emAndamento && emAndamento.valor === valor) return emAndamento.promessa;
    if(valor.replace(/\D/g, '') === ''){ ultimo = {valor: valor, achado: null}; return Promise.resolve(null); }
    var url = '/clientes/documento-repetido.json?cpf_cnpj=' + encodeURIComponent(valor) + (excluirId ? '&excluir=' + encodeURIComponent(excluirId) : '');
    var promessa = fetch(url, {headers: {'Accept': 'application/json'}, credentials: 'same-origin'})
      .then(function(r){ if(!r.ok) throw new Error(String(r.status)); return r.json(); })
      .then(function(d){ var achado = d && d.repetido ? d : null; ultimo = {valor: valor, achado: achado}; return achado; })
      .catch(function(){ return null; })                  // sem resposta: sem aviso aqui (o servidor ainda avisa depois de salvar), e a falha não fica guardada
      .then(function(achado){ if(emAndamento && emAndamento.valor === valor) emAndamento = null; return achado; });
    emAndamento = {valor: valor, promessa: promessa};
    return promessa;
  }

  function atualizar(){
    var valor = valorDigitado();
    if(!mudou()){ esconder(); return; }
    consultar().then(function(achado){
      if(valorDigitado() !== valor) return;               // a pessoa já digitou outra coisa: esta resposta ficou velha
      if(achado) mostrar(achado); else esconder();
    });
  }

  campo.addEventListener('input', function(){
    clearTimeout(espera);
    if(!ultimo || ultimo.valor !== valorDigitado()) esconder();         // o aviso é de outro documento: some enquanto a pessoa digita
    espera = setTimeout(atualizar, 500);
  });
  campo.addEventListener('change', function(){ clearTimeout(espera); atualizar(); });

  function pergunta(achado){
    return quemJaTem(achado) + '\n\n' + (excluirId ? 'Salvar mesmo assim?' : 'Cadastrar mesmo assim?');
  }

  form.addEventListener('submit', function(ev){
    if(liberado || !mudou()) return;
    var valor = valorDigitado();
    if(ultimo && ultimo.valor === valor && !ultimo.achado) return;
    // é repetido, ou a resposta ainda não chegou (a pessoa digitou e já clicou em Salvar): segura o envio, pergunta se for o caso e envia de novo
    ev.preventDefault();
    var botao = ev.submitter;
    clearTimeout(espera);
    consultar().then(function(achado){
      return !achado || perguntar(pergunta(achado), {acao: excluirId ? 'Salvar mesmo assim' : 'Cadastrar mesmo assim'}).then(function(confirmou){
        if(!confirmou) mostrar(achado);
        return confirmou;
      });
    }).then(function(segue){
      if(!segue) return;
      liberado = true;
      if(form.requestSubmit) form.requestSubmit(botao); else form.submit();
      liberado = false;
    });
  });
})();
