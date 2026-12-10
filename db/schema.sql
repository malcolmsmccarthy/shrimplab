--
-- PostgreSQL database dump
--

\restrict 80sRx1KVmxYT77YnzyDoQrSOU0d7oC5phELqBCTVeXGjXcSL3TcQptSpHXBiaMI

-- Dumped from database version 17
-- Dumped by pg_dump version 17

SET statement_timeout = 0;
SET lock_timeout = 0;
SET idle_in_transaction_session_timeout = 0;
SET transaction_timeout = 0;
SET client_encoding = 'SQL_ASCII';
SET standard_conforming_strings = on;
SELECT pg_catalog.set_config('search_path', '', false);
SET check_function_bodies = false;
SET xmloption = content;
SET client_min_messages = warning;
SET row_security = off;

--
-- Name: timescaledb; Type: EXTENSION; Schema: -; Owner: -
--

CREATE EXTENSION IF NOT EXISTS timescaledb WITH SCHEMA public;


--
-- Name: EXTENSION timescaledb; Type: COMMENT; Schema: -; Owner: 
--

COMMENT ON EXTENSION timescaledb IS 'Enables scalable inserts and complex queries for time-series data (Community Edition)';


--
-- Name: log_reading(bigint, timestamp with time zone, double precision, integer, double precision, double precision, double precision, integer, double precision, double precision, bigint, integer); Type: FUNCTION; Schema: public; Owner: postgres
--

CREATE FUNCTION public.log_reading(p_tank_id bigint, p_ts timestamp with time zone, p_ph double precision, p_ph_raw integer, p_water_temp_c double precision, p_air_temp_c double precision, p_tds_ppm double precision, p_ec_us integer, p_humidity_pct double precision, p_pressure_hpa double precision, p_boot_id bigint, p_uptime_s integer) RETURNS void
    LANGUAGE plpgsql SECURITY DEFINER
    SET search_path TO ''
    AS $$
DECLARE
    v_owner_id bigint;
BEGIN
    SELECT owner_id INTO v_owner_id FROM public.tanks WHERE tank_id = p_tank_id;
    IF v_owner_id IS NULL THEN
        RAISE EXCEPTION 'unknown tank_id %', p_tank_id;
    END IF;
    INSERT INTO public.readings
      (tank_id, owner_id, ts, ph, ph_raw, water_temp_c, air_temp_c, tds_ppm, ec_us,
       humidity_pct, pressure_hpa, boot_id, uptime_s)
    VALUES
      (p_tank_id, v_owner_id, p_ts, p_ph, p_ph_raw, p_water_temp_c, p_air_temp_c,
       p_tds_ppm, p_ec_us, p_humidity_pct, p_pressure_hpa, p_boot_id, p_uptime_s)
    ON CONFLICT (tank_id, ts) DO NOTHING;
END;
$$;


ALTER FUNCTION public.log_reading(p_tank_id bigint, p_ts timestamp with time zone, p_ph double precision, p_ph_raw integer, p_water_temp_c double precision, p_air_temp_c double precision, p_tds_ppm double precision, p_ec_us integer, p_humidity_pct double precision, p_pressure_hpa double precision, p_boot_id bigint, p_uptime_s integer) OWNER TO postgres;

SET default_tablespace = '';

SET default_table_access_method = heap;

--
-- Name: readings; Type: TABLE; Schema: public; Owner: postgres
--

CREATE TABLE public.readings (
    tank_id bigint NOT NULL,
    owner_id bigint NOT NULL,
    ts timestamp with time zone NOT NULL,
    ph real,
    ph_raw integer,
    water_temp_c real,
    air_temp_c real,
    tds_ppm real,
    ec_us integer,
    humidity_pct real,
    pressure_hpa real,
    boot_id bigint,
    uptime_s integer
);

ALTER TABLE ONLY public.readings FORCE ROW LEVEL SECURITY;


ALTER TABLE public.readings OWNER TO postgres;

--
-- Name: _hyper_1_1_chunk; Type: TABLE; Schema: _timescaledb_internal; Owner: postgres
--

CREATE TABLE _timescaledb_internal._hyper_1_1_chunk (
    CONSTRAINT constraint_1 CHECK (((ts >= '2026-06-18 00:00:00+00'::timestamp with time zone) AND (ts < '2026-06-25 00:00:00+00'::timestamp with time zone)))
)
INHERITS (public.readings);


ALTER TABLE _timescaledb_internal._hyper_1_1_chunk OWNER TO postgres;

--
-- Name: _hyper_1_2_chunk; Type: TABLE; Schema: _timescaledb_internal; Owner: postgres
--

CREATE TABLE _timescaledb_internal._hyper_1_2_chunk (
    CONSTRAINT constraint_2 CHECK (((ts >= '2026-06-11 00:00:00+00'::timestamp with time zone) AND (ts < '2026-06-18 00:00:00+00'::timestamp with time zone)))
)
INHERITS (public.readings);


ALTER TABLE _timescaledb_internal._hyper_1_2_chunk OWNER TO postgres;

--
-- Name: owners; Type: TABLE; Schema: public; Owner: postgres
--

CREATE TABLE public.owners (
    owner_id bigint NOT NULL,
    name text NOT NULL,
    email text,
    created_at timestamp with time zone DEFAULT now() NOT NULL
);


ALTER TABLE public.owners OWNER TO postgres;

--
-- Name: owners_owner_id_seq; Type: SEQUENCE; Schema: public; Owner: postgres
--

ALTER TABLE public.owners ALTER COLUMN owner_id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME public.owners_owner_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: tanks; Type: TABLE; Schema: public; Owner: postgres
--

CREATE TABLE public.tanks (
    tank_id bigint NOT NULL,
    owner_id bigint NOT NULL,
    name text NOT NULL,
    species text,
    line text,
    created_at timestamp with time zone DEFAULT now() NOT NULL
);

ALTER TABLE ONLY public.tanks FORCE ROW LEVEL SECURITY;


ALTER TABLE public.tanks OWNER TO postgres;

--
-- Name: tanks_tank_id_seq; Type: SEQUENCE; Schema: public; Owner: postgres
--

ALTER TABLE public.tanks ALTER COLUMN tank_id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME public.tanks_tank_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: _hyper_1_1_chunk 1_readings_pkey; Type: CONSTRAINT; Schema: _timescaledb_internal; Owner: postgres
--

ALTER TABLE ONLY _timescaledb_internal._hyper_1_1_chunk
    ADD CONSTRAINT "1_readings_pkey" PRIMARY KEY (tank_id, ts);


--
-- Name: _hyper_1_2_chunk 2_readings_pkey; Type: CONSTRAINT; Schema: _timescaledb_internal; Owner: postgres
--

ALTER TABLE ONLY _timescaledb_internal._hyper_1_2_chunk
    ADD CONSTRAINT "2_readings_pkey" PRIMARY KEY (tank_id, ts);


--
-- Name: owners owners_email_key; Type: CONSTRAINT; Schema: public; Owner: postgres
--

ALTER TABLE ONLY public.owners
    ADD CONSTRAINT owners_email_key UNIQUE (email);


--
-- Name: owners owners_pkey; Type: CONSTRAINT; Schema: public; Owner: postgres
--

ALTER TABLE ONLY public.owners
    ADD CONSTRAINT owners_pkey PRIMARY KEY (owner_id);


--
-- Name: readings readings_pkey; Type: CONSTRAINT; Schema: public; Owner: postgres
--

ALTER TABLE ONLY public.readings
    ADD CONSTRAINT readings_pkey PRIMARY KEY (tank_id, ts);


--
-- Name: tanks tanks_pkey; Type: CONSTRAINT; Schema: public; Owner: postgres
--

ALTER TABLE ONLY public.tanks
    ADD CONSTRAINT tanks_pkey PRIMARY KEY (tank_id);


--
-- Name: _hyper_1_1_chunk_readings_owner_id_ts_idx; Type: INDEX; Schema: _timescaledb_internal; Owner: postgres
--

CREATE INDEX _hyper_1_1_chunk_readings_owner_id_ts_idx ON _timescaledb_internal._hyper_1_1_chunk USING btree (owner_id, ts DESC);


--
-- Name: _hyper_1_1_chunk_readings_ts_idx; Type: INDEX; Schema: _timescaledb_internal; Owner: postgres
--

CREATE INDEX _hyper_1_1_chunk_readings_ts_idx ON _timescaledb_internal._hyper_1_1_chunk USING btree (ts DESC);


--
-- Name: _hyper_1_2_chunk_readings_owner_id_ts_idx; Type: INDEX; Schema: _timescaledb_internal; Owner: postgres
--

CREATE INDEX _hyper_1_2_chunk_readings_owner_id_ts_idx ON _timescaledb_internal._hyper_1_2_chunk USING btree (owner_id, ts DESC);


--
-- Name: _hyper_1_2_chunk_readings_ts_idx; Type: INDEX; Schema: _timescaledb_internal; Owner: postgres
--

CREATE INDEX _hyper_1_2_chunk_readings_ts_idx ON _timescaledb_internal._hyper_1_2_chunk USING btree (ts DESC);


--
-- Name: readings_owner_id_ts_idx; Type: INDEX; Schema: public; Owner: postgres
--

CREATE INDEX readings_owner_id_ts_idx ON public.readings USING btree (owner_id, ts DESC);


--
-- Name: readings_ts_idx; Type: INDEX; Schema: public; Owner: postgres
--

CREATE INDEX readings_ts_idx ON public.readings USING btree (ts DESC);


--
-- Name: tanks_owner_id_idx; Type: INDEX; Schema: public; Owner: postgres
--

CREATE INDEX tanks_owner_id_idx ON public.tanks USING btree (owner_id);


--
-- Name: _hyper_1_1_chunk readings_owner_id_fkey; Type: FK CONSTRAINT; Schema: _timescaledb_internal; Owner: postgres
--

ALTER TABLE ONLY _timescaledb_internal._hyper_1_1_chunk
    ADD CONSTRAINT readings_owner_id_fkey FOREIGN KEY (owner_id) REFERENCES public.owners(owner_id);


--
-- Name: _hyper_1_2_chunk readings_owner_id_fkey; Type: FK CONSTRAINT; Schema: _timescaledb_internal; Owner: postgres
--

ALTER TABLE ONLY _timescaledb_internal._hyper_1_2_chunk
    ADD CONSTRAINT readings_owner_id_fkey FOREIGN KEY (owner_id) REFERENCES public.owners(owner_id);


--
-- Name: _hyper_1_1_chunk readings_tank_id_fkey; Type: FK CONSTRAINT; Schema: _timescaledb_internal; Owner: postgres
--

ALTER TABLE ONLY _timescaledb_internal._hyper_1_1_chunk
    ADD CONSTRAINT readings_tank_id_fkey FOREIGN KEY (tank_id) REFERENCES public.tanks(tank_id);


--
-- Name: _hyper_1_2_chunk readings_tank_id_fkey; Type: FK CONSTRAINT; Schema: _timescaledb_internal; Owner: postgres
--

ALTER TABLE ONLY _timescaledb_internal._hyper_1_2_chunk
    ADD CONSTRAINT readings_tank_id_fkey FOREIGN KEY (tank_id) REFERENCES public.tanks(tank_id);


--
-- Name: readings readings_owner_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: postgres
--

ALTER TABLE ONLY public.readings
    ADD CONSTRAINT readings_owner_id_fkey FOREIGN KEY (owner_id) REFERENCES public.owners(owner_id);


--
-- Name: readings readings_tank_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: postgres
--

ALTER TABLE ONLY public.readings
    ADD CONSTRAINT readings_tank_id_fkey FOREIGN KEY (tank_id) REFERENCES public.tanks(tank_id);


--
-- Name: tanks tanks_owner_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: postgres
--

ALTER TABLE ONLY public.tanks
    ADD CONSTRAINT tanks_owner_id_fkey FOREIGN KEY (owner_id) REFERENCES public.owners(owner_id);


--
-- Name: readings; Type: ROW SECURITY; Schema: public; Owner: postgres
--

ALTER TABLE public.readings ENABLE ROW LEVEL SECURITY;

--
-- Name: tanks; Type: ROW SECURITY; Schema: public; Owner: postgres
--

ALTER TABLE public.tanks ENABLE ROW LEVEL SECURITY;

--
-- Name: readings tenant_isolation_readings; Type: POLICY; Schema: public; Owner: postgres
--

CREATE POLICY tenant_isolation_readings ON public.readings USING ((owner_id = (current_setting('app.current_owner'::text, true))::bigint));


--
-- Name: tanks tenant_isolation_tanks; Type: POLICY; Schema: public; Owner: postgres
--

CREATE POLICY tenant_isolation_tanks ON public.tanks USING ((owner_id = (current_setting('app.current_owner'::text, true))::bigint));


--
-- Name: SCHEMA public; Type: ACL; Schema: -; Owner: pg_database_owner
--

GRANT USAGE ON SCHEMA public TO tank_app;
GRANT USAGE ON SCHEMA public TO tanklab_reader;


--
-- Name: FUNCTION log_reading(p_tank_id bigint, p_ts timestamp with time zone, p_ph double precision, p_ph_raw integer, p_water_temp_c double precision, p_air_temp_c double precision, p_tds_ppm double precision, p_ec_us integer, p_humidity_pct double precision, p_pressure_hpa double precision, p_boot_id bigint, p_uptime_s integer); Type: ACL; Schema: public; Owner: postgres
--

REVOKE ALL ON FUNCTION public.log_reading(p_tank_id bigint, p_ts timestamp with time zone, p_ph double precision, p_ph_raw integer, p_water_temp_c double precision, p_air_temp_c double precision, p_tds_ppm double precision, p_ec_us integer, p_humidity_pct double precision, p_pressure_hpa double precision, p_boot_id bigint, p_uptime_s integer) FROM PUBLIC;
GRANT ALL ON FUNCTION public.log_reading(p_tank_id bigint, p_ts timestamp with time zone, p_ph double precision, p_ph_raw integer, p_water_temp_c double precision, p_air_temp_c double precision, p_tds_ppm double precision, p_ec_us integer, p_humidity_pct double precision, p_pressure_hpa double precision, p_boot_id bigint, p_uptime_s integer) TO tank_app;


--
-- Name: TABLE readings; Type: ACL; Schema: public; Owner: postgres
--

GRANT SELECT,INSERT ON TABLE public.readings TO tank_app;
GRANT SELECT ON TABLE public.readings TO tanklab_reader;


--
-- Name: TABLE _hyper_1_1_chunk; Type: ACL; Schema: _timescaledb_internal; Owner: postgres
--

GRANT SELECT,INSERT ON TABLE _timescaledb_internal._hyper_1_1_chunk TO tank_app;
GRANT SELECT ON TABLE _timescaledb_internal._hyper_1_1_chunk TO tanklab_reader;


--
-- Name: TABLE _hyper_1_2_chunk; Type: ACL; Schema: _timescaledb_internal; Owner: postgres
--

GRANT SELECT,INSERT ON TABLE _timescaledb_internal._hyper_1_2_chunk TO tank_app;
GRANT SELECT ON TABLE _timescaledb_internal._hyper_1_2_chunk TO tanklab_reader;


--
-- Name: TABLE owners; Type: ACL; Schema: public; Owner: postgres
--

GRANT SELECT ON TABLE public.owners TO tank_app;
GRANT SELECT ON TABLE public.owners TO tanklab_reader;


--
-- Name: TABLE tanks; Type: ACL; Schema: public; Owner: postgres
--

GRANT SELECT,INSERT ON TABLE public.tanks TO tank_app;
GRANT SELECT ON TABLE public.tanks TO tanklab_reader;


--
-- PostgreSQL database dump complete
--

\unrestrict 80sRx1KVmxYT77YnzyDoQrSOU0d7oC5phELqBCTVeXGjXcSL3TcQptSpHXBiaMI

