package io.uap.banking;
import io.uap.core.*;
import io.uap.core.spi.ExtensionRuns;
import io.uap.core.spi.ExtensionStore;
import static io.uap.core.Json.*;
import static org.junit.jupiter.api.Assertions.*;
import static org.mockito.Mockito.*;
import java.util.*;
import org.junit.jupiter.api.*;
import org.springframework.beans.factory.ObjectProvider;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.test.context.bean.override.mockito.MockitoBean;

@SpringBootTest(classes=CoreApplication.class,properties={"spring.datasource.url=jdbc:h2:mem:business-agent-chat;DB_CLOSE_DELAY=-1","uap.dev-token=chat-test-only","uap.service-token=chat-test-internal","uap.outbox-enabled=false"})
class BusinessAgentChatTest {
 @Autowired PlatformService platform;@Autowired ExtensionStore p;@Autowired Json json;@MockitoBean RemoteServices remote;
 Identity who=new Identity("chat-test","u1",Set.of("ADMIN"));
 BankingService bank;HarnessService harness;BusinessApplicationService business;RunService runs;EnvironmentBindingService env;BusinessAgentChatService service;
 @BeforeEach void setup(){
  p.jdbc().update("DELETE FROM platform_assets WHERE tenant_id='chat-test'");p.jdbc().update("DELETE FROM agent_turns WHERE tenant_id='chat-test'");p.jdbc().update("DELETE FROM agent_sessions WHERE tenant_id='chat-test'");bank=mock(BankingService.class);harness=mock(HarnessService.class);business=mock(BusinessApplicationService.class);runs=mock(RunService.class);env=mock(EnvironmentBindingService.class);
  when(env.environmentId()).thenReturn("test-live");when(business.apps(any())).thenReturn(List.of());when(bank.customer(any())).thenReturn("C1");when(bank.config()).thenReturn(Map.of("packageId","test-bank","packageVersion","1.2.0"));
  when(env.released(any(),eq("test-bank"))).thenReturn(Map.of("id","test-bank","version","1.2.0","metadata",Map.of("taskContract","product-recommendation/1"),"agents",List.of(Map.of("id","wealth-loan-recommender","name","产品助手","skillIds",List.of("recommend"))),"skills",List.of(Map.of("id","recommend","name","产品推荐"))));
  when(bank.create(any(),any())).thenReturn(Map.of("id","bank-source","revision",1));when(bank.session(any(),eq("bank-source"))).thenReturn(Map.of("id","bank-source","revision",1));
  var bindings=new EndUserBindings(List.of());var adapters=List.<AgentAdapter>of(new HarnessAgentAdapter(platform,business,harness),new BankingAgentAdapter(p,json,bank,env,unavailable(),unavailable()));service=new BusinessAgentChatService(new AgentInvocationService(platform,runs,env,json,new AgentChannelService(platform,json,bindings),bindings,adapters));
 }
 Map<String,Object> create(){return service.create(who,Map.of("agentKey","bank:recommendation","clientSessionId","s1"));}
 void stubRun(String rid){
  when(runs.get(any(),eq(rid))).thenReturn(Map.of("id",rid,"status","COMPLETED","version","1.2.0","createdAt","2026-11-12T00:00:00Z","updatedAt","2026-11-12T00:00:01Z","artifactId","a1","result",Map.of("summary","按实际规则核验完成","modelUsed",true,"facts",List.of())));
  when(runs.row(any(),eq(rid))).thenReturn(Map.of("subject_id","u1","result_payload","{}"));
 }
 @Test void catalogOnlyIncludesCurrentGrantedBankCapabilityAndSupportsSearch(){var all=service.agents(who,"产品",0);assertEquals(1,list(all.get("items")).size());assertTrue(list(service.agents(who,"无关",0).get("items")).isEmpty());when(bank.customer(any())).thenThrow(new ApiException(403,"DENIED","未授权"));assertTrue(list(service.agents(who,"",0).get("items")).isEmpty());}
 @Test void unconfiguredTechnicalPackageDoesNotMasqueradeAsAReadyBusinessConversation(){when(business.apps(any())).thenReturn(List.of(Map.of("id","technical","version","1.0.0","agentId","a","agentName","技术校验员","inputSchema",Map.of(),"readiness",Map.of("ready",true))));when(business.latestPackage(any(),eq("technical"))).thenReturn(Map.of("agents",List.of(Map.of("id","a"))));var card=list(service.agents(who,"技术",0).get("items")).getFirst();assertEquals(false,card.get("ready"));assertThrows(ApiException.class,()->service.create(who,Map.of("agentKey","app:technical","clientSessionId","technical-s1")));verify(harness,never()).create(any(),any());}
 @Test void configuredApplicationUsesItsPublishedHarnessAgentAndOriginalTurnProtocol(){when(business.apps(any())).thenReturn(List.of(Map.of("id","business-app","version","2.0.0","agentId","published-agent","agentName","业务员工","inputSchema",Map.of(),"readiness",Map.of("ready",true))));when(business.latestPackage(any(),eq("business-app"))).thenReturn(Map.of("businessApp",Map.of("mode","model","agentId","published-agent"),"agents",List.of(Map.of("id","published-agent"))));when(harness.create(any(),any())).thenReturn(Map.of("id","h-source","revision",1));when(harness.get(any(),eq("h-source"))).thenReturn(Map.of("revision",1));when(harness.turn(any(),eq("h-source"),any())).thenReturn(Map.of("run",Map.of("id","h-run")));stubRun("h-run");var s=service.create(who,Map.of("agentKey","app:business-app","clientSessionId","h1"));var result=service.turn(who,str(s,"id"),Map.of("prompt","处理事项","clientTurnId","t1","expectedRevision",1));assertEquals("h-run",result.get("lastRunId"));verify(harness).create(eq(who),argThat(body->"2.0.0".equals(body.get("version"))&&"published-agent".equals(body.get("agentId"))));verify(harness).turn(eq(who),eq("h-source"),argThat(body->"t1".equals(body.get("clientTurnId"))));}
 @Test void createIsIdempotentAndNeverAcceptsClientIdentityOrVersion(){var one=create();assertEquals(one.get("id"),create().get("id"));verify(bank,times(1)).create(any(),any());assertThrows(ApiException.class,()->service.create(who,Map.of("agentKey","bank:recommendation","clientSessionId","s2","customerId","C2")));assertThrows(ApiException.class,()->service.create(who,Map.of("agentKey","bank:recommendation","clientSessionId","s2","version","0.0.0")));}
 @Test void sameCustomerCannotReadAnotherUsersConversation(){var session=create();assertThrows(ApiException.class,()->service.get(new Identity("chat-test","u2",Set.of("ADMIN")),str(session,"id")));assertThrows(ApiException.class,()->service.get(new Identity("other","u1",Set.of("ADMIN")),str(session,"id")));}
 @Test void historicalSessionsDoNotCrossEnvironmentOrRevokedCustomerGrant(){var session=create();when(env.environmentId()).thenReturn("another");assertThrows(ApiException.class,()->service.get(who,str(session,"id")));when(env.environmentId()).thenReturn("test-live");when(bank.customer(any())).thenThrow(new ApiException(403,"REVOKED","撤回"));assertThrows(ApiException.class,()->service.get(who,str(session,"id")));}
 @Test void turnIdempotencyRetainsOriginalRunAndRejectsDifferentMessage(){var s=create();stubRun("r1");when(bank.message(any(),eq("bank-source"),any())).thenReturn(Map.of("runId","r1"));var body=Map.<String,Object>of("clientTurnId","m1","expectedRevision",1,"prompt","5万元理财","inputs",Map.of());var first=service.turn(who,str(s,"id"),body);var again=service.turn(who,str(s,"id"),body);assertEquals("r1",first.get("lastRunId"));assertEquals("r1",again.get("lastRunId"));verify(bank,times(1)).message(any(),any(),any());assertThrows(ApiException.class,()->service.turn(who,str(s,"id"),Map.of("clientTurnId","m1","expectedRevision",1,"prompt","其他问题")));}
 @Test void unknownSubmissionRemainsQueryableAndCannotProduceANewExecution(){var s=create();when(bank.message(any(),any(),any())).thenThrow(new ApiException(503,"TIMEOUT","结果未知"));var body=Map.<String,Object>of("clientTurnId","m1","expectedRevision",1,"prompt","处理事项");assertThrows(ApiException.class,()->service.turn(who,str(s,"id"),body));var read=service.get(who,str(s,"id"));assertEquals(true,read.get("submissionUnknown"));assertEquals(true,read.get("busy"));service.turn(who,str(s,"id"),body);verify(bank,times(1)).message(any(),any(),any());assertThrows(ApiException.class,()->service.turn(who,str(s,"id"),Map.of("clientTurnId","m2","expectedRevision",1,"prompt","再试一次")));}
 @Test void forgedInputsAndStaleRevisionAreRejectedBeforeBankExecution(){var s=create();assertThrows(ApiException.class,()->service.turn(who,str(s,"id"),Map.of("clientTurnId","m1","expectedRevision",1,"prompt","请求","inputs",Map.of("customerId","C2"))));assertThrows(ApiException.class,()->service.turn(who,str(s,"id"),Map.of("clientTurnId","m1","expectedRevision",2,"prompt","请求")));verify(bank,never()).message(any(),any(),any());}
 @Test void processRequiresRunMembershipAndProjectsOnlyAuditableEventMetadata(){var s=create();assertThrows(ApiException.class,()->service.process(who,str(s,"id"),"unrelated-run",0));var event=Map.<String,Object>of("seq",1,"type","tool-completed","data",Map.of("capabilityId","bank.facts.query","argumentsDigest","h1","preview","customer secret raw values","reasoning_content","private analysis","client_secret","credential"));var safe=BusinessAgentChatService.safeEvent(event);assertEquals(Map.of("capabilityId","bank.facts.query","argumentsDigest","h1"),safe.get("data"));}
 @Test void missingIdentityIsAVisiblePreflightQuestionNotAFakeModelRun(){var s=create();when(bank.message(any(),any(),any())).thenThrow(new ApiException(422,"CUSTOMER_ID_REQUIRED","请提供客户ID"));var result=service.turn(who,str(s,"id"),Map.of("clientTurnId","identity-1","expectedRevision",1,"prompt","我有5万元"));assertEquals(false,result.get("busy"));assertEquals("",result.get("lastRunId"));var last=list(result.get("messages")).getLast();assertEquals(true,last.get("preflightOnly"));assertEquals(false,last.get("modelUsed"));assertEquals("NEED_INPUT",map(last.get("decision")).get("state"));assertEquals(false,map(result.get("customerContext")).get("confirmed"));verify(runs,never()).get(any(),any());}
 @Test void laterIdentityConfirmationPreservesTheUnexecutedBusinessQuestion(){var s=create();when(bank.message(any(),any(),any())).thenThrow(new ApiException(422,"CUSTOMER_ID_REQUIRED","请提供客户ID"));service.turn(who,str(s,"id"),Map.of("clientTurnId","identity-1","expectedRevision",1,"prompt","5万元，首次购买，接受波动"));stubRun("confirmed-run");doReturn(Map.of("runId","confirmed-run")).when(bank).message(any(),any(),any());service.turn(who,str(s,"id"),Map.of("clientTurnId","identity-2","expectedRevision",1,"prompt","客户ID：C1"));verify(bank).message(eq(who),eq("bank-source"),argThat(body->str(body,"message").contains("5万元，首次购买，接受波动")&&str(body,"message").contains("客户ID：C1")));}
 /** The workbench has no end-user channel: these providers are never available. */
 static <T> ObjectProvider<T> unavailable() {
        return new ObjectProvider<>() {
            @Override
            public T getObject() {
                throw new ApiException(503, "END_USER_CHANNEL_UNAVAILABLE", "工作台会话不经过终端用户渠道");
            }

            @Override
            public T getObject(Object... args) {
                return getObject();
            }

            @Override
            public T getIfAvailable() {
                return null;
            }

            @Override
            public T getIfUnique() {
                return null;
            }
        };
    }
}
