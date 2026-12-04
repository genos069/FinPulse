# ---- build stage: Maven + JDK 21 (matches <java.version>21</java.version> in pom.xml) ----
FROM maven:3.9-eclipse-temurin-21 AS build
WORKDIR /build
COPY pom.xml .
RUN mvn -B -q dependency:go-offline
COPY src ./src
# Tests need a live MongoDB, so they are skipped in the image build.
RUN mvn -B -q package -DskipTests

# ---- runtime stage ----
FROM eclipse-temurin:21-jre
WORKDIR /app
RUN useradd --system --no-create-home appuser
COPY --from=build /build/target/*.jar app.jar
USER appuser

# Render injects PORT; application.properties already reads server.port=${PORT:8080}.
# Memory flags keep the JVM inside Render's 512 MB free instance.
ENV JAVA_TOOL_OPTIONS="-XX:MaxRAMPercentage=65 -XX:+UseSerialGC -Xss512k -XX:TieredStopAtLevel=1"
EXPOSE 10000
ENTRYPOINT ["java", "-jar", "/app/app.jar"]
