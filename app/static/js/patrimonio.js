// Escolha do nº de patrimônio nas telas de contrato e de relatório.
//
// Equipamento com unidades cadastradas: uma lista com as unidades — as que estão com outro cliente ou
// em manutenção aparecem desabilitadas, com o motivo. Equipamento sem unidades: campo de texto opcional.
// O servidor confere tudo de novo (validar_patrimonios, em app/utils.py).
//
// `unidades`: [{patrimonio, livre, motivo}] do equipamento (vazio = sem unidades cadastradas).
// `valor`: o que o campo deve mostrar; um valor que não está na lista (contrato antigo, texto livre)
// continua aparecendo, marcado como "fora do cadastro", para não se perder sem ninguém perceber.
function montarCampoPatrimonio(campo, unidades, valor, aoMudar, obrigatorio){
  let novo;
  if(typeof window !== "undefined" && window.limparErroDoCampo) window.limparErroDoCampo(campo);      // o aviso do campo antigo não fica embaixo do novo
  // o limite de tamanho do campo de texto (COD-08) passa de um campo para o seguinte, mesmo quando no meio do caminho ele foi uma lista de unidades (a lista não tem maxlength: guarda o número em data-limite)
  const limite = campo.getAttribute("maxlength") || (campo.dataset && campo.dataset.limite) || "";
  if(unidades && unidades.length){
    novo = document.createElement("select");
    novo.add(new Option("Escolha a unidade…", ""));
    unidades.forEach(function(u){
      const opt = new Option(u.livre ? u.patrimonio : u.patrimonio + " — " + u.motivo, u.patrimonio);
      opt.disabled = !u.livre;
      novo.add(opt);
    });
    if(valor && !unidades.some(function(u){ return u.patrimonio === valor; })){
      novo.add(new Option(valor + " — fora do cadastro", valor));
    }
    novo.required = !!obrigatorio;
    if(limite) novo.dataset.limite = limite;
  } else {
    novo = document.createElement("input");
    novo.type = "text";
    novo.placeholder = "opcional";
    if(limite) novo.setAttribute("maxlength", limite);
  }
  novo.name = campo.name;
  novo.className = campo.className;
  // o nome do campo (ACE-02): quem lê a tela pelo leitor de tela perdia o nome do campo quando ele era refeito (o `id` que o rótulo liga e o aria-label do original ficavam para trás)
  ["id", "aria-label", "aria-labelledby", "aria-describedby"].forEach(function(atributo){
    if(campo.hasAttribute(atributo)) novo.setAttribute(atributo, campo.getAttribute(atributo));
  });
  if(campo.style.cssText) novo.style.cssText = campo.style.cssText;
  novo.value = valor || "";
  if(aoMudar) novo.addEventListener("input", aoMudar);
  campo.replaceWith(novo);
  return novo;
}
