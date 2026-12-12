package io.uap.core;

import static org.junit.jupiter.api.Assertions.*;
import static org.mockito.Mockito.*;
import java.nio.file.*;
import java.util.*;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;

/** Core build identity over the running jar and its extension jars, and the engine identities read from /health. */
class SnapshotReuseIdentityTest {
 @TempDir Path temporary;

 @Test void coreBuildCoversTheJarAndEveryExtensionJar() throws Exception {
  Path jar=temporary.resolve("core.jar");Files.writeString(jar,"TEST_ONLY core");Path ext=Files.createDirectories(temporary.resolve("extensions"));
  String plain=SnapshotReuseIdentity.coreBuild(jar.toString(),ext.toString());
  assertTrue(plain.matches("sha256:[0-9a-f]{64}"));assertEquals(plain,SnapshotReuseIdentity.coreBuild(jar.toString(),ext.toString()));
  Files.writeString(ext.resolve("core-banking.jar"),"TEST_ONLY banking");Files.writeString(ext.resolve("notes.txt"),"ignored");
  String banking=SnapshotReuseIdentity.coreBuild(jar.toString(),ext.toString());assertNotEquals(plain,banking,"an added extension changes the build");
  Files.writeString(ext.resolve("core-banking.jar"),"TEST_ONLY banking v2");
  assertNotEquals(banking,SnapshotReuseIdentity.coreBuild(jar.toString(),ext.toString()),"a changed extension changes the build");
  Files.writeString(jar,"TEST_ONLY core v2");
  assertNotEquals(plain,SnapshotReuseIdentity.coreBuild(jar.toString(),null));
 }

 @Test void unknownWhenNotRunningFromASingleJar() {
  assertNull(SnapshotReuseIdentity.coreBuild(temporary.toString(),null));
  assertNull(SnapshotReuseIdentity.coreBuild("a.jar"+java.io.File.pathSeparator+"b.jar",null));
  assertNull(SnapshotReuseIdentity.coreBuild(temporary.resolve("missing.jar").toString(),null));
  assertNull(SnapshotReuseIdentity.coreBuild(null,null));
 }

 @Test void engineIdentityComesFromHealthAndIsCachedAndValidated() throws Exception {
  Path jar=temporary.resolve("core.jar");Files.writeString(jar,"TEST_ONLY core");
  String engine="sha256:"+"2".repeat(64),store="00000000-0000-4000-8000-000000000001";
  var remote=mock(RemoteServices.class);
  when(remote.health(any())).thenReturn(Map.of("status","REACHABLE","details",Map.of("build",engine,"snapshotStore",store)));
  var id=new SnapshotReuseIdentity(remote,SnapshotReuseIdentity.coreBuild(jar.toString(),null));
  var current=id.current();assertEquals(engine,current.get("engineBuild"));assertEquals(store,current.get("snapshotStore"));
  assertEquals(SnapshotReuseIdentity.coreBuild(jar.toString(),null),current.get("coreBuild"));
  id.current();verify(remote,times(1)).health(any());
  assertEquals(current,id.record(Map.of("engineBuild",engine,"snapshotStore",store)));
  assertNull(id.record(Map.of("engineBuild","dev","snapshotStore",store)));assertNull(id.record(Map.of("snapshotStore",store)));
  var unreachable=mock(RemoteServices.class);when(unreachable.health(any())).thenReturn(Map.of("status","UNAVAILABLE"));
  assertNull(new SnapshotReuseIdentity(unreachable,"sha256:"+"1".repeat(64)).current());
  var noBuild=mock(RemoteServices.class);when(noBuild.health(any())).thenReturn(Map.of("status","REACHABLE","details",Map.of("snapshotStore",store)));
  assertNull(new SnapshotReuseIdentity(noBuild,"sha256:"+"1".repeat(64)).current(),"an engine not running from its jar is unknown");
  assertNull(new SnapshotReuseIdentity(remote,null).current());assertNull(new SnapshotReuseIdentity(remote,null).record(Map.of("engineBuild",engine,"snapshotStore",store)));
 }
}
