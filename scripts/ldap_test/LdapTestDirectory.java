package ldaptest;

import com.unboundid.ldap.listener.InMemoryDirectoryServer;
import com.unboundid.ldap.listener.InMemoryDirectoryServerConfig;
import com.unboundid.ldap.listener.InMemoryListenerConfig;
import com.unboundid.ldap.sdk.OperationType;
import com.unboundid.util.ssl.KeyStoreKeyManager;
import com.unboundid.util.ssl.SSLUtil;
import com.unboundid.util.ssl.TrustStoreTrustManager;

import java.io.FileInputStream;
import java.net.InetAddress;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.Properties;

/** Development-only loopback LDAPS server. */
public final class LdapTestDirectory {
    private LdapTestDirectory() { }

    public static void main(String[] args) throws Exception {
        if (args.length != 1) {
            throw new IllegalArgumentException("expected generated directory path");
        }
        Path directory = Path.of(args[0]).toAbsolutePath();
        Properties values = new Properties();
        try (FileInputStream source = new FileInputStream(directory.resolve("directory.properties").toFile())) {
            values.load(source);
        }
        char[] password = values.getProperty("keystore.password").toCharArray();
        KeyStoreKeyManager keyManager = new KeyStoreKeyManager(
                directory.resolve("server.p12").toString(), password, "PKCS12", "ldap-test");
        TrustStoreTrustManager trustManager = new TrustStoreTrustManager(
                directory.resolve("truststore.p12").toFile(), password, "PKCS12", true);
        SSLUtil ssl = new SSLUtil(keyManager, trustManager);
        InMemoryListenerConfig listener = InMemoryListenerConfig.createLDAPSConfig(
                "ldaps", InetAddress.getByName("127.0.0.1"), 0,
                ssl.createSSLServerSocketFactory(), ssl.createSSLSocketFactory());
        InMemoryDirectoryServerConfig config = new InMemoryDirectoryServerConfig(values.getProperty("base.dn"));
        config.setSchema(null);
        config.setListenerConfigs(listener);
        config.setAllowedOperationTypes(OperationType.BIND, OperationType.SEARCH, OperationType.UNBIND);
        config.setAuthenticationRequiredOperationTypes(OperationType.SEARCH);
        config.addAdditionalBindCredentials(values.getProperty("service.dn"), values.getProperty("service.password"));
        InMemoryDirectoryServer server = new InMemoryDirectoryServer(config);
        server.importFromLDIF(true, directory.resolve("directory.ldif").toFile());
        server.startListening();
        int port = server.getListenPort("ldaps");
        Files.writeString(directory.resolve("ready.json"), "{\"port\":" + port + ",\"uri\":\"ldaps://127.0.0.1:" + port + "\"}");
        System.out.println("LDAPS test directory ready");
        System.out.flush();
        Thread.currentThread().join();
    }
}
