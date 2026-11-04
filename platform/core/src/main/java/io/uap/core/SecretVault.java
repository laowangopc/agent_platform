package io.uap.core;
import java.util.*;
import java.nio.charset.StandardCharsets;
import java.security.SecureRandom;
import javax.crypto.Cipher;
import javax.crypto.spec.*;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.stereotype.Component;
/** AES-GCM credentials use a deployment-owned key; never derive from bearer/service tokens. */
@Component
public class SecretVault {
 final String encodedKey;final Json json;final SecureRandom random=new SecureRandom();
 public SecretVault(Json j,@Value("${uap.secret-key:}")String key){json=j;encodedKey=key;}
 SecretKeySpec key(){try{byte[] bytes=Base64.getDecoder().decode(encodedKey);if(bytes.length!=32)throw new IllegalArgumentException();return new SecretKeySpec(bytes,"AES");}catch(Exception e){throw new ApiException(503,"VAULT_KEY_UNCONFIGURED","Configure UAP_SECRET_KEY as Base64-encoded 32 random bytes before storing credentials");}}
 public String encrypt(Map<String,Object> data,String aad){if(data.isEmpty())return "";try{byte[] nonce=new byte[12];random.nextBytes(nonce);var cipher=Cipher.getInstance("AES/GCM/NoPadding");cipher.init(Cipher.ENCRYPT_MODE,key(),new GCMParameterSpec(128,nonce));cipher.updateAAD(aad.getBytes(StandardCharsets.UTF_8));return Base64.getEncoder().encodeToString(nonce)+"."+Base64.getEncoder().encodeToString(cipher.doFinal(json.write(data).getBytes(StandardCharsets.UTF_8)));}catch(ApiException e){throw e;}catch(Exception e){throw new ApiException(503,"VAULT_ENCRYPTION_FAILED","Credentials could not be encrypted");}}
 public Map<String,Object> decrypt(String value,String aad){if(value.isBlank())return Map.of();try{String[] parts=value.split("[.]");var cipher=Cipher.getInstance("AES/GCM/NoPadding");cipher.init(Cipher.DECRYPT_MODE,key(),new GCMParameterSpec(128,Base64.getDecoder().decode(parts[0])));cipher.updateAAD(aad.getBytes(StandardCharsets.UTF_8));return json.read(new String(cipher.doFinal(Base64.getDecoder().decode(parts[1])),StandardCharsets.UTF_8));}catch(ApiException e){throw e;}catch(Exception e){throw new ApiException(503,"VAULT_DECRYPTION_FAILED","Credentials could not be decrypted; restore the correct deployment key");}}
}
