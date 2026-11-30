// Ordem de serviço: a conta a pagar do custo (peças e serviços externos já marcam).
// (Antes ficava dentro de app/templates/manutencao_os_detalhe.html; foi para um arquivo próprio na Fase 6.)
  (function(){
    var cat = document.querySelector('form[action$="/custos"] select[name="categoria"]');
    var caixa = document.getElementById('custo-gerar-conta');
    var campos = document.getElementById('custo-conta-campos'), venc = document.getElementById('custo-conta-venc');
    var forn = document.getElementById('custo-fornecedor'), data = document.getElementById('custo-vencimento');
    function atualizar(){
      var on = caixa.checked;
      campos.style.display = on ? '' : 'none'; venc.style.display = on ? '' : 'none';
      forn.disabled = !on; data.disabled = !on; forn.required = on; data.required = on;
    }
    // peças e serviços externos costumam vir de fornecedor: já marca a conta (dá para desmarcar)
    cat.addEventListener('change', function(){ caixa.checked = (cat.value === 'pecas' || cat.value === 'servicos_externos'); atualizar(); });
    caixa.addEventListener('change', atualizar);
    atualizar();
  })();
  
