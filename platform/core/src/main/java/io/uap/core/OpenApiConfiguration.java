package io.uap.core;
import org.springframework.context.annotation.*;
import io.swagger.v3.oas.models.*;
import io.swagger.v3.oas.models.info.Info;
import io.swagger.v3.oas.models.security.*;
@Configuration
public class OpenApiConfiguration {
 @Bean OpenAPI platformOpenApi(){return new OpenAPI().info(new Info().title("Universal Agent Platform Core").version("1.0.0").description("Authenticated tenant-scoped package, object, snapshot, execution and artifact APIs. Synthetic fixtures do not constitute production qualification.")).components(new Components().addSecuritySchemes("bearerAuth",new SecurityScheme().type(SecurityScheme.Type.HTTP).scheme("bearer"))).addSecurityItem(new SecurityRequirement().addList("bearerAuth"));}
}
