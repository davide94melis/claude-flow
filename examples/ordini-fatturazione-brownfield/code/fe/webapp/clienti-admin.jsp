<%-- Rif. ultima modifica: OF-2051 --%>
<%@ page contentType="text/html; charset=ISO-8859-1" %>
<%@ page import="java.util.*, java.math.BigDecimal" %>
<%@ page import="it.demo.of.clienti.*, it.demo.of.common.BusinessException" %>
<%!
    private static String h(String s) {
        if (s == null) {
            return "";
        }
        return s.replaceAll("&", "&amp;").replaceAll("<", "&lt;").replaceAll(">", "&gt;").replaceAll("\"", "&quot;");
    }

    private static String vuotoSeNullo(String s) {
        return s == null ? "" : s;
    }

    private static BigDecimal importo(String testo) {
        try {
            return new BigDecimal(testo.trim().replace(',', '.'));
        } catch (Exception e) {
            return BigDecimal.ZERO;
        }
    }
%>
<%
    // Schermata riservata agli amministratori: il ruolo sta in sessione (lo mette il filtro di accesso).
    String utente = (String) session.getAttribute("utente");
    String ruolo = (String) session.getAttribute("ruolo");
    if (utente == null) {
        response.sendError(HttpServletResponse.SC_UNAUTHORIZED);
        return;
    }
    if (!"ADMIN".equals(ruolo)) {
        response.sendError(HttpServletResponse.SC_FORBIDDEN);
        return;
    }
    request.setCharacterEncoding("ISO-8859-1");

    CustomerService customerService = new CustomerService();
    String messaggio = null;
    String errore = null;

    // --- salvataggio (POST della scheda): idCliente = 0 vuol dire cliente nuovo -------------------
    if ("POST".equals(request.getMethod()) && "salva".equals(request.getParameter("azione"))) {
        Customer c = new Customer();
        try {
            c.setIdCliente(Long.parseLong(request.getParameter("idCliente")));
        } catch (Exception e) {
            c.setIdCliente(0);
        }
        c.setCompanyName(request.getParameter("companyName"));
        c.setCodFiscale(request.getParameter("codFiscale"));
        c.setPartitaIva(request.getParameter("partitaIva"));
        c.setReferente(request.getParameter("referente"));
        c.setEmail(request.getParameter("email"));
        c.setIban(request.getParameter("iban"));
        c.setIndirizzo(request.getParameter("indirizzo"));
        c.setCap(request.getParameter("cap"));
        c.setCitta(request.getParameter("citta"));
        c.setProv(request.getParameter("prov"));
        c.setTipoPag(request.getParameter("tipoPag"));
        c.setCreditLimit(importo(request.getParameter("creditLimit")));
        c.setFlgAttivo("S");
        try {
            Customer salvato = customerService.salva(c);
            messaggio = "Cliente " + salvato.getIdCliente() + " salvato.";
        } catch (BusinessException e) {
            errore = e.getCodice() + ": " + e.getMessage();
        }
    }

    List<Customer> clienti = customerService.elencoAttivi();

    // Cliente da modificare: scelto dall'elenco con ?id=, altrimenti scheda vuota.
    Customer scelto = new Customer();
    String pId = request.getParameter("id");
    if (pId != null) {
        for (Customer c : clienti) {
            if (String.valueOf(c.getIdCliente()).equals(pId.trim())) {
                scelto = c;
            }
        }
    }
%>
<html>
<head>
<title>Anagrafica clienti</title>
<script type="text/javascript" src="js/comune.js"></script>
<script type="text/javascript" src="js/ordine.js"></script>
<style type="text/css">
  body { font-family: Verdana, Arial, sans-serif; font-size: 12px; margin: 16px; }
  table.elenco { border-collapse: collapse; }
  table.elenco th { background-color: #003366; color: #ffffff; padding: 3px 8px; text-align: left; }
  table.elenco td { border-bottom: 1px solid #cccccc; padding: 3px 8px; }
  td.err { color: #aa0000; }
  .ok { color: #006600; font-weight: bold; }
  .ko { color: #aa0000; font-weight: bold; }
</style>
</head>
<body>
<p><a href="menu.jsp">Menu</a> &raquo; Anagrafica clienti</p>
<h2>Anagrafica clienti</h2>
<% if (messaggio != null) { %><p class="ok"><%= h(messaggio) %></p><% } %>
<% if (errore != null) { %><p class="ko"><%= h(errore) %></p><% } %>

<table class="elenco" cellpadding="0" cellspacing="0">
<tr><th>Codice</th><th>Ragione sociale</th><th>Partita IVA</th><th>Citta</th><th>Pagamento</th><th align="right">Fido</th><th></th></tr>
<% for (Customer c : clienti) { %>
<tr onmouseover="evidenzia(this, true)" onmouseout="evidenzia(this, false)">
  <td><%= c.getIdCliente() %></td>
  <td><%= h(c.getCompanyName()) %></td>
  <td><%= h(c.getPartitaIva()) %></td>
  <td><%= h(c.getCitta()) %> <%= h(c.getProv()) %></td>
  <td><%= h(c.getTipoPag()) %></td>
  <td align="right"><%= c.getCreditLimit() %></td>
  <td><a href="clienti-admin.jsp?id=<%= c.getIdCliente() %>">Modifica</a></td>
</tr>
<% } %>
</table>

<h3><%= scelto.getIdCliente() == 0 ? "Nuovo cliente" : "Modifica cliente " + scelto.getIdCliente() %></h3>
<form name="cliente" method="post" action="clienti-admin.jsp" onsubmit="return controllaCliente(this)">
<input type="hidden" name="azione" value="salva">
<input type="hidden" name="idCliente" value="<%= scelto.getIdCliente() %>">
<table cellpadding="2">
<tr><td>Ragione sociale</td><td><input type="text" name="companyName" size="40" value="<%= h(scelto.getCompanyName()) %>"></td><td class="err" id="companyName_err"></td></tr>
<tr><td>Codice fiscale</td><td><input type="text" name="codFiscale" size="20" value="<%= h(scelto.getCodFiscale()) %>"></td><td></td></tr>
<tr><td>Partita IVA</td><td><input type="text" name="partitaIva" size="20" value="<%= h(scelto.getPartitaIva()) %>"></td><td class="err" id="partitaIva_err"></td></tr>
<tr><td>Referente</td><td><input type="text" name="referente" size="30" value="<%= h(scelto.getReferente()) %>"></td><td></td></tr>
<tr><td>Email</td><td><input type="text" name="email" size="30" value="<%= h(scelto.getEmail()) %>"></td><td class="err" id="email_err"></td></tr>
<tr><td>IBAN</td><td><input type="text" name="iban" size="30" value="<%= h(scelto.getIban()) %>"></td><td></td></tr>
<tr><td>Indirizzo</td><td><input type="text" name="indirizzo" size="40" value="<%= h(scelto.getIndirizzo()) %>"></td><td></td></tr>
<tr><td>CAP</td><td><input type="text" name="cap" size="6" value="<%= h(scelto.getCap()) %>"></td><td class="err" id="cap_err"></td></tr>
<tr><td>Citta</td><td><input type="text" name="citta" size="24" value="<%= h(scelto.getCitta()) %>"></td><td></td></tr>
<tr><td>Provincia</td><td><input type="text" name="prov" size="3" value="<%= h(scelto.getProv()) %>"></td><td class="err" id="prov_err"></td></tr>
<tr>
  <td>Pagamento</td>
  <td>
    <select name="tipoPag">
      <option value="BA"<%= "BA".equals(scelto.getTipoPag()) ? " selected" : "" %>>BA - bonifico anticipato</option>
      <option value="BV"<%= "BV".equals(scelto.getTipoPag()) ? " selected" : "" %>>BV - bonifico a vista fattura</option>
      <option value="RB"<%= "RB".equals(scelto.getTipoPag()) ? " selected" : "" %>>RB - ricevuta bancaria</option>
      <option value="RD"<%= "RD".equals(scelto.getTipoPag()) ? " selected" : "" %>>RD - rimessa diretta</option>
    </select>
  </td><td></td>
</tr>
<tr><td>Fido</td><td><input type="text" name="creditLimit" size="12" value="<%= scelto.getCreditLimit() == null ? "0" : scelto.getCreditLimit().toString() %>"></td><td class="err" id="creditLimit_err"></td></tr>
</table>
<p><input type="submit" value="Salva"></p>
</form>
</body>
</html>
