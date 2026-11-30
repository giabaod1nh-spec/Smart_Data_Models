import java.nio.file.*;
import java.sql.*;
import java.util.*;

/** Read-only preflight using existing Spring configuration; no secret output. */
class StageBPostgresProbe {
    static String configured(Properties source,String environment,String property) {
        return System.getenv().getOrDefault(environment,source.getProperty(property,""));
    }
    public static void main(String[] args) throws Exception {
        Properties source=new Properties();
        try(var reader=Files.newBufferedReader(Path.of(args[0]))) { source.load(reader); }
        // Local profile contains no datasource overrides; Docker profile's
        // container hostname is not a host execution endpoint.
        String url=configured(source,"SPRING_DATASOURCE_URL","spring.datasource.url");
        Properties connection=new Properties();
        connection.setProperty("user",configured(source,"SPRING_DATASOURCE_USERNAME","spring.datasource.username"));
        connection.setProperty("password",configured(source,"SPRING_DATASOURCE_PASSWORD","spring.datasource.password"));
        connection.setProperty("readOnly","true");
        connection.setProperty("readOnlyMode","always");
        connection.setProperty("connectTimeout","2");
        connection.setProperty("socketTimeout","4");
        connection.setProperty("options","-c default_transaction_read_only=on -c statement_timeout=3000");
        try(Connection database=DriverManager.getConnection(url,connection)) {
            database.setReadOnly(true);
            database.setAutoCommit(false);
            try(Statement query=database.createStatement();ResultSet result=query.executeQuery(
                    "SELECT current_setting('transaction_read_only'),current_setting('server_version')")) {
                result.next();
                if(!"on".equals(result.getString(1))) throw new IllegalStateException("Read-only transaction is required");
                System.out.println("{\"status\":\"CONNECTED_READ_ONLY\",\"transactionReadOnly\":true,\"serverVersion\":\""+
                    result.getString(2).replaceAll("[^0-9A-Za-z. ()_-]","")+"\"}");
            }
            if(args.length>1 && "--admin-preflight".equals(args[1])) {
                String seed=source.getProperty("app.security.admin.username","");
                String login=System.getenv().getOrDefault("STAGE_B_ADMIN_USERNAME",seed);
                try(PreparedStatement query=database.prepareStatement("SELECT EXISTS(SELECT 1 FROM public.users WHERE username=?)")) {
                    query.setString(1,seed);
                    try(ResultSet result=query.executeQuery()) {
                        result.next();
                        if(!result.getBoolean(1)) {
                            System.out.println("{\"status\":\"EXISTING_SEED_ADMIN_REQUIRED\"}");
                            System.exit(3);
                        }
                    }
                    query.setString(1,login);
                    try(ResultSet result=query.executeQuery()) {
                        result.next();
                        if(!result.getBoolean(1)) {
                            System.out.println("{\"status\":\"EXISTING_LOGIN_ADMIN_REQUIRED\"}");
                            System.exit(3);
                        }
                    }
                }
                System.out.println("{\"status\":\"EXISTING_ADMIN_PRECHECK_PASS\",\"businessWritesRequired\":false}");
            }
            database.rollback();
        } catch(SQLException error) {
            String state=Objects.toString(error.getSQLState(),"UNKNOWN").replaceAll("[^0-9A-Z]","");
            String category="28P01".equals(state)?"PASSWORD_AUTHENTICATION_FAILED":
                "3D000".equals(state)?"CONFIGURED_DATABASE_NOT_FOUND":"READ_ONLY_CONNECTION_FAILED";
            System.out.println("{\"status\":\""+category+"\",\"sqlState\":\""+state+"\"}");
            System.exit(2);
        }
    }
}
