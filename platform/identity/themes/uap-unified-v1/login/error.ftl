<#-- Based on the installed Keycloak 26.3.5 error.ftl (Apache-2.0).
     Only explicit session/cookie errors restart the product's PKCE login. -->
<#import "template.ftl" as layout>
<#assign recoverLogin=false>
<#if message?has_content>
    <#list ["cookieNotFoundMessage", "expiredCodeMessage", "expiredActionMessage", "sessionNotActiveMessage", "invalidCodeMessage"] as key>
        <#if message.summary == msg(key)><#assign recoverLogin=true></#if>
    </#list>
</#if>
<@layout.registrationLayout displayMessage=false; section>
    <#if section = "header">
        <#if recoverLogin>${msg("uapSessionExpiredTitle")}<#else>${kcSanitize(msg("errorTitle"))?no_esc}</#if>
    <#elseif section = "form">
        <div id="kc-error-message"<#if recoverLogin> data-uap-login-recovery="session"</#if>>
            <#if recoverLogin>
                <p id="uap-login-recovery-status" class="instruction" role="status" aria-live="polite"
                   data-blocked-text="${msg("uapSessionRecoveryBlocked")}">${msg("uapSessionRecovering")}</p>
                <p><a id="uap-login-return" class="uap-login-return" href="/platform/?reauth=1">${msg("uapReturnToLogin")}</a></p>
                <noscript><p class="instruction">${msg("uapSessionRecoveryManual")}</p></noscript>
                <script type="module" src="${url.resourcesPath}/js/login-recovery-v1.js"></script>
            <#else>
                <p class="instruction">${kcSanitize(message.summary)?no_esc}</p>
                <p><a id="uap-login-return" class="uap-login-return" href="/platform/">${msg("uapReturnToLogin")}</a></p>
            </#if>
        </div>
    </#if>
</@layout.registrationLayout>
